"""Fixed AWS SDK calls using one least-privilege STS session per operation."""

import json
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from importlib import import_module
from typing import Annotated, Any
from uuid import UUID

from agentops_domain.execution import redact
from agentops_domain.manifest import Slug, StrictModel
from agentops_domain.policy import Resource
from agentops_domain.tools import JSON, ValidatedCall, validate_call, validate_result
from agentops_telemetry.runtime import operation
from pydantic import Field, StringConstraints, model_validator

Account = Annotated[str, StringConstraints(pattern=r"^\d{12}$")]
RoleARN = Annotated[
    str,
    StringConstraints(pattern=r"^arn:aws:iam::\d{12}:role/[A-Za-z0-9_+=,.@/-]{1,128}$"),
]
Instance = Annotated[
    str, StringConstraints(pattern=r"^i-(?:[a-f0-9]{8}|[a-f0-9]{17})$")
]
Bucket = Annotated[
    str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
]
LogGroup = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_./#-]{1,256}$")]
Region = Annotated[str, StringConstraints(pattern=r"^(eu-west-2|us-east-1|us-west-2)$")]
ClientFactory = Callable[[str, str, dict[str, str]], Any]


class Profile(StrictModel):
    team_id: UUID = Field(strict=False)
    environment: Slug
    account: Account
    region: Region
    alias: Slug
    role_arn: RoleARN
    instances: dict[Instance, Slug] = Field(default_factory=dict, max_length=100)
    buckets: dict[Slug, Bucket] = Field(default_factory=dict, max_length=20)
    log_groups: dict[Slug, LogGroup] = Field(default_factory=dict, max_length=20)
    inspect_roles: dict[Slug, RoleARN] = Field(default_factory=dict, max_length=20)
    cost_read: bool = False

    @model_validator(mode="after")
    def match_account(self) -> "Profile":
        prefix = f"arn:aws:iam::{self.account}:role/"
        if self.account == "000000000000" or any(
            not arn.startswith(prefix)
            for arn in (self.role_arn, *self.inspect_roles.values())
        ):
            raise ValueError("AWS roles must match the configured sandbox account.")
        return self


class ProfileConfig(StrictModel):
    profiles: list[Profile] = Field(min_length=1, max_length=100)


@dataclass(frozen=True)
class Scope:
    team: UUID
    execution: UUID
    environment: str
    account: str
    region: str
    profile: str
    sandbox: bool


@dataclass(frozen=True)
class AWSResult:
    data: JSON
    provider_request_id: str


class ScopeDenied(ValueError):
    """The fixed tool request has no scoped AWS authorization."""


def sdk_factory(service: str, region: str, credentials: dict[str, str]) -> Any:
    boto3 = import_module("boto3")
    botocore = import_module("botocore.config")
    session = boto3.session.Session()
    if not credentials:
        if (
            service != "sts"
            or not re.fullmatch(
                r"/v2/credentials/[0-9a-f-]{36}",
                os.environ.get("AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", ""),
            )
            or not (
                (base := session.get_credentials()) and base.method == "container-role"
            )
        ):
            raise ScopeDenied("AWS tools require the gateway task role.")
    return session.client(
        service,
        region_name=region,
        config=botocore.Config(
            connect_timeout=2,
            read_timeout=4,
            proxies={},
            retries={"total_max_attempts": 1},
            ignore_configured_endpoint_urls=True,
        ),
        **credentials,
    )


def policy_for(profile: Profile, call: ValidatedCall, *, describe_only: bool) -> str:
    args = call.arguments
    account, region = profile.account, profile.region
    name = call.tool.name
    describe = ("ec2:DescribeInstances", "*", region, False)
    statements: list[tuple[str, str, str | None, bool]]
    if describe_only or name == "aws.ec2.list_instances":
        statements = [describe]
    else:
        match name:
            case "aws.ec2.reboot_instance":
                resource = (
                    f"arn:aws:ec2:{region}:{account}:instance/{args['instance_id']}"
                )
                statements = [describe, ("ec2:RebootInstances", resource, region, True)]
            case "aws.cloudwatch.get_metrics":
                statements = [
                    describe,
                    ("cloudwatch:GetMetricStatistics", "*", region, False),
                ]
            case "aws.cloudwatch.query_demo_logs":
                resource = f"arn:aws:logs:{region}:{account}:log-group:{profile.log_groups[args['log_group_alias']]}"
                statements = [("logs:FilterLogEvents", resource, region, False)]
            case "aws.s3.inspect_bucket":
                resource = f"arn:aws:s3:::{profile.buckets[args['bucket_alias']]}"
                statements = [
                    ("s3:GetBucketPublicAccessBlock", resource, region, False)
                ]
            case "aws.iam.inspect_demo_role":
                resource = profile.inspect_roles[args["role_alias"]]
                statements = [
                    ("iam:GetRole", resource, None, False),
                    ("iam:ListRolePolicies", resource, None, False),
                ]
            case "aws.cost.get_usage":
                statements = [("ce:GetCostAndUsage", "*", "us-east-1", False)]
            case _:
                raise ScopeDenied("Tool has no scoped AWS method.")
    rules = []
    for action, resource, requested_region, managed in statements:
        statement: JSON = {"Effect": "Allow", "Action": action, "Resource": resource}
        condition = (
            {"aws:RequestedRegion": requested_region} if requested_region else {}
        )
        if managed:
            condition["ec2:ResourceTag/AgentOpsManaged"] = "true"
        if condition:
            statement["Condition"] = {"StringEquals": condition}
        rules.append(statement)
    return json.dumps(
        {"Version": "2012-10-17", "Statement": rules}, separators=(",", ":")
    )


def request_id(reply: JSON) -> str:
    value = reply["ResponseMetadata"]["RequestId"]
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[a-zA-Z0-9/_+=-]{8,128}", value)
        or value != redact(value)
    ):
        raise ValueError("SDK response has no safe request identifier.")
    return value


class AWSAdapter:
    def __init__(
        self, config: ProfileConfig, factory: ClientFactory = sdk_factory
    ) -> None:
        self.factory = factory
        self.profiles = {
            (
                item.team_id,
                item.environment,
                item.account,
                item.region,
                item.alias,
            ): item
            for item in config.profiles
        }
        if len(self.profiles) != len(config.profiles):
            raise ValueError("AWS tool profile is not unique.")

    def scoped(self, scope: Scope, call: ValidatedCall) -> Profile:
        profile = self.profiles.get(
            (scope.team, scope.environment, scope.account, scope.region, scope.profile)
        )
        valid = validate_call(call.tool.name, call.tool.version, call.arguments)
        if not scope.sandbox or profile is None or valid != call:
            raise ScopeDenied("Tool call has no configured AWS scope.")
        args = call.arguments
        for field, catalog in (
            ("instance_id", profile.instances),
            ("bucket_alias", profile.buckets),
            ("log_group_alias", profile.log_groups),
            ("role_alias", profile.inspect_roles),
        ):
            if field in args and args[field] not in catalog:
                raise ScopeDenied("AWS resource is out of scope.")
        if args.get("region", scope.region) != scope.region or (
            call.tool.name == "aws.cost.get_usage" and not profile.cost_read
        ):
            raise ScopeDenied("AWS environment is out of scope.")
        return profile

    @contextmanager
    def credentials(
        self,
        scope: Scope,
        profile: Profile,
        call: ValidatedCall,
        *,
        describe_only: bool = False,
    ) -> Iterator[dict[str, str]]:
        sdk_errors = import_module("botocore.exceptions")
        credentials: dict[str, str] = {}
        try:
            with (
                operation("aws.sts", execution=scope.execution),
                self.client("sts", profile.region, {}) as sts,
            ):
                reply = sts.assume_role(
                    RoleArn=profile.role_arn,
                    RoleSessionName=f"agentops-{scope.execution.hex}",
                    SourceIdentity=str(scope.execution),
                    DurationSeconds=900,
                    Tags=[{"Key": "AgentOpsTeam", "Value": str(scope.team)}],
                    Policy=policy_for(profile, call, describe_only=describe_only),
                )
            returned = reply["Credentials"]
            if returned["Expiration"] <= datetime.now(UTC) + timedelta(seconds=30):
                raise ScopeDenied("AWS session expires too soon.")
            credentials.update(
                aws_access_key_id=returned["AccessKeyId"],
                aws_secret_access_key=returned["SecretAccessKey"],
                aws_session_token=returned["SessionToken"],
            )
            del returned, reply
            yield credentials
        except (
            sdk_errors.BotoCoreError,
            sdk_errors.ClientError,
            KeyError,
            TypeError,
            InvalidOperation,
        ):
            raise OSError("AWS operation returned no validated result.") from None
        finally:
            credentials.clear()

    @contextmanager
    def client(
        self, service: str, region: str, credentials: dict[str, str]
    ) -> Iterator[Any]:
        client = self.factory(service, region, credentials)
        try:
            yield client
        finally:
            client.close()

    @staticmethod
    def managed(reply: JSON, profile: Profile) -> list[JSON]:
        instances: list[JSON] = []
        for reservation in reply["Reservations"]:
            if reservation["OwnerId"] != profile.account:
                raise ScopeDenied("AWS resource owner did not match.")
            for item in reservation["Instances"]:
                if item["InstanceId"] not in profile.instances:
                    raise ScopeDenied("AWS returned an unregistered instance.")
                tags = {tag["Key"]: tag["Value"] for tag in item.get("Tags", [])}
                if tags.get("AgentOpsManaged") != "true":
                    continue
                instances.append(
                    {
                        "id": item["InstanceId"],
                        "state": item["State"]["Name"],
                        "tags": {
                            k: redact(str(v))[:128]
                            for k, v in tags.items()
                            if k in {"Name", "AgentOpsManaged"} and v
                        },
                    }
                )
        if len(instances) > 100 or reply.get("NextToken"):
            raise ScopeDenied("AWS resource result exceeded scope.")
        return instances

    def verify_instance(
        self, credentials: dict[str, str], profile: Profile, identifier: str
    ) -> Resource:
        with self.client("ec2", profile.region, credentials) as ec2:
            reply = ec2.describe_instances(InstanceIds=[identifier])
        scoped = self.managed(reply, profile)
        if len(scoped) != 1 or scoped[0]["id"] != identifier:
            raise ScopeDenied("AWS instance could not be verified.")
        return Resource(
            known=True,
            alias=profile.instances[identifier],
            tags={"AgentOpsManaged": "true"},
        )

    def resource(self, scope: Scope, call: ValidatedCall) -> Resource:
        profile = self.scoped(scope, call)
        args = call.arguments
        if "instance_id" in args:
            with self.credentials(
                scope, profile, call, describe_only=True
            ) as credentials:
                return self.verify_instance(credentials, profile, args["instance_id"])
        for field in ("bucket_alias", "log_group_alias", "role_alias"):
            if field in args:
                return Resource(known=True, alias=args[field])
        return Resource(known=True)

    def execute(self, scope: Scope, call: ValidatedCall) -> AWSResult:
        profile = self.scoped(scope, call)
        with (
            operation("aws.tool", execution=scope.execution),
            self.credentials(scope, profile, call) as credentials,
        ):
            data, identifier = self.perform(profile, credentials, call)
        validate_result(call.tool, data)
        return AWSResult(data, identifier)

    def perform(
        self, profile: Profile, credentials: dict[str, str], call: ValidatedCall
    ) -> tuple[JSON, str]:
        args = call.arguments
        region = profile.region
        now = datetime.now(UTC).replace(second=0, microsecond=0)
        data: JSON
        match call.tool.name:
            case "aws.ec2.list_instances":
                if not profile.instances:
                    raise ScopeDenied("No instances are registered.")
                with self.client("ec2", region, credentials) as ec2:
                    reply = ec2.describe_instances(
                        InstanceIds=sorted(profile.instances)
                    )
                data = {
                    "instances": [
                        instance
                        for instance in self.managed(reply, profile)
                        if "state" not in args or instance["state"] == args["state"]
                    ]
                }
            case "aws.ec2.reboot_instance":
                self.verify_instance(credentials, profile, args["instance_id"])
                with self.client("ec2", region, credentials) as ec2:
                    reply = ec2.reboot_instances(InstanceIds=[args["instance_id"]])
                data = {"request_id": UUID(request_id(reply)).hex}
            case "aws.cloudwatch.get_metrics":
                self.verify_instance(credentials, profile, args["instance_id"])
                with self.client("cloudwatch", region, credentials) as cloudwatch:
                    reply = cloudwatch.get_metric_statistics(
                        Namespace="AWS/EC2",
                        MetricName=args["metric"],
                        Dimensions=[
                            {"Name": "InstanceId", "Value": args["instance_id"]}
                        ],
                        StartTime=now - timedelta(minutes=args["window_minutes"]),
                        EndTime=now,
                        Period=60,
                        Statistics=["Average"],
                    )
                data = {
                    "points": [
                        {
                            "timestamp": item["Timestamp"]
                            .astimezone(UTC)
                            .strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "value": item["Average"],
                        }
                        for item in sorted(
                            reply["Datapoints"], key=lambda item: item["Timestamp"]
                        )[:60]
                    ]
                }
            case "aws.cloudwatch.query_demo_logs":
                with self.client("logs", region, credentials) as logs:
                    reply = logs.filter_log_events(
                        logGroupName=profile.log_groups[args["log_group_alias"]],
                        startTime=int(
                            (
                                now - timedelta(minutes=args["window_minutes"])
                            ).timestamp()
                            * 1000
                        ),
                        endTime=int(now.timestamp() * 1000),
                        limit=50,
                    )
                data = {
                    "lines": [
                        redact(item["message"])[:1024]
                        for item in reply["events"][:50]
                        if item.get("message")
                    ]
                }
            case "aws.s3.inspect_bucket":
                with self.client("s3", region, credentials) as s3:
                    reply = s3.get_public_access_block(
                        Bucket=profile.buckets[args["bucket_alias"]],
                        ExpectedBucketOwner=profile.account,
                    )
                block = reply["PublicAccessBlockConfiguration"]
                data = {
                    key: block[value]
                    for key, value in {
                        "block_public_acls": "BlockPublicAcls",
                        "ignore_public_acls": "IgnorePublicAcls",
                        "block_public_policy": "BlockPublicPolicy",
                        "restrict_public_buckets": "RestrictPublicBuckets",
                    }.items()
                }
            case "aws.iam.inspect_demo_role":
                approved = profile.inspect_roles[args["role_alias"]]
                name = approved.rsplit("/", 1)[-1]
                with self.client("iam", region, credentials) as iam:
                    role = iam.get_role(RoleName=name)["Role"]
                    if role["Arn"] != approved:
                        raise ScopeDenied(
                            "AWS role did not match its registered identity."
                        )
                    reply = iam.list_role_policies(RoleName=name, MaxItems=10)
                if reply["IsTruncated"]:
                    raise ScopeDenied("Role summary exceeds the contract.")
                data = {
                    "inline_policy_count": len(reply["PolicyNames"]),
                    "has_permissions_boundary": bool(role.get("PermissionsBoundary")),
                }
            case "aws.cost.get_usage":
                with self.client("ce", "us-east-1", credentials) as ce:
                    reply = ce.get_cost_and_usage(
                        TimePeriod={
                            "Start": str(now.date() - timedelta(days=args["days"])),
                            "End": str(now.date()),
                        },
                        Granularity="MONTHLY",
                        Metrics=["UnblendedCost"],
                        Filter={
                            "Dimensions": {
                                "Key": "LINKED_ACCOUNT",
                                "Values": [profile.account],
                            }
                        },
                        GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
                    )
                if reply.get("NextPageToken"):
                    raise ScopeDenied("Cost summary exceeds the allowed page.")
                totals: dict[str, Decimal] = {}
                for period in reply["ResultsByTime"]:
                    for group in period["Groups"]:
                        cost = group["Metrics"]["UnblendedCost"]
                        if cost["Unit"] != "USD":
                            raise ScopeDenied("Unexpected cost currency.")
                        key = redact(group["Keys"][0])[:128]
                        totals[key] = totals.get(key, Decimal(0)) + Decimal(
                            cost["Amount"]
                        )
                data = {
                    "services": [
                        {"service": key, "cost_microusd": int(value * 1_000_000)}
                        for key, value in sorted(totals.items())
                    ]
                }
            case _:
                raise ScopeDenied("Tool has no AWS method.")
        return data, request_id(reply)
