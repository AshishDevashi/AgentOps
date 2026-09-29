"""Verify the AWS request and response contracts without a credential provider."""

import json
from contextlib import ExitStack
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from importlib import import_module
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from agentops_domain.tools import JSON, validate_call

from tools.aws.real import (
    AWSAdapter,
    Profile,
    ProfileConfig,
    Scope,
    ScopeDenied,
    policy_for,
)

ACCOUNT = "123456789012"
REGION = "eu-west-2"
INSTANCE = "i-00000000000000001"
ROLE = f"arn:aws:iam::{ACCOUNT}:role/dev/agentops-tools"
INSPECT = f"arn:aws:iam::{ACCOUNT}:role/dev/agentops-synthetic"
NOW = datetime(2026, 12, 1, 12, tzinfo=UTC)
REQUEST = "a5d06438-649a-4f7b-9f97-9173daafc305"
META = {"ResponseMetadata": {"RequestId": REQUEST}}


@pytest.fixture(autouse=True)
def isolate_aws_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_CONFIG_FILE", "/dev/null")
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", "/dev/null")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.delenv("AWS_PROFILE", raising=False)


def profile_for(team: UUID) -> Profile:
    return Profile(
        team_id=team,
        environment="sandbox",
        account=ACCOUNT,
        region=REGION,
        alias="scoped-tools",
        role_arn=ROLE,
        instances={INSTANCE: "demo-instance"},
        buckets={"demo-bucket": "synthetic-test-bucket"},
        log_groups={"demo-logs": "/synthetic/test"},
        inspect_roles={"demo-role": INSPECT},
        cost_read=True,
    )


def instances(owner: str = ACCOUNT, managed: str = "true") -> JSON:
    return {
        **META,
        "Reservations": [
            {
                "OwnerId": owner,
                "Instances": [
                    {
                        "InstanceId": INSTANCE,
                        "State": {"Code": 16, "Name": "running"},
                        "Tags": [{"Key": "AgentOpsManaged", "Value": managed}],
                    },
                ],
            },
        ],
    }


def expected_operations(tool: str) -> list[tuple[str, str, JSON, JSON]]:
    describe = ("ec2", "describe_instances", instances(), {"InstanceIds": [INSTANCE]})
    match tool:
        case "aws.ec2.list_instances":
            return [describe]
        case "aws.ec2.reboot_instance":
            return [
                describe,
                ("ec2", "reboot_instances", META, {"InstanceIds": [INSTANCE]}),
            ]
        case "aws.cloudwatch.get_metrics":
            return [
                describe,
                (
                    "cloudwatch",
                    "get_metric_statistics",
                    {**META, "Datapoints": [{"Timestamp": NOW, "Average": 12.0}]},
                    {
                        "Namespace": "AWS/EC2",
                        "MetricName": "CPUUtilization",
                        "Dimensions": [{"Name": "InstanceId", "Value": INSTANCE}],
                        "StartTime": NOW - timedelta(minutes=10),
                        "EndTime": NOW,
                        "Period": 60,
                        "Statistics": ["Average"],
                    },
                ),
            ]
        case "aws.cloudwatch.query_demo_logs":
            return [
                (
                    "logs",
                    "filter_log_events",
                    {**META, "events": [{"message": "password=synthetic-marker"}]},
                    {
                        "logGroupName": "/synthetic/test",
                        "limit": 50,
                        "startTime": int(
                            (NOW - timedelta(minutes=10)).timestamp() * 1000
                        ),
                        "endTime": int(NOW.timestamp() * 1000),
                    },
                )
            ]
        case "aws.s3.inspect_bucket":
            return [
                (
                    "s3",
                    "get_public_access_block",
                    {
                        **META,
                        "PublicAccessBlockConfiguration": {
                            "BlockPublicAcls": True,
                            "IgnorePublicAcls": True,
                            "BlockPublicPolicy": True,
                            "RestrictPublicBuckets": True,
                        },
                    },
                    {"Bucket": "synthetic-test-bucket", "ExpectedBucketOwner": ACCOUNT},
                )
            ]
        case "aws.iam.inspect_demo_role":
            return [
                (
                    "iam",
                    "get_role",
                    {
                        **META,
                        "Role": {
                            "Path": "/dev/",
                            "RoleName": "agentops-synthetic",
                            "RoleId": "S" * 21,
                            "Arn": INSPECT,
                            "CreateDate": NOW,
                        },
                    },
                    {"RoleName": "agentops-synthetic"},
                ),
                (
                    "iam",
                    "list_role_policies",
                    {**META, "PolicyNames": ["ReadOnly"], "IsTruncated": False},
                    {"RoleName": "agentops-synthetic", "MaxItems": 10},
                ),
            ]
        case "aws.cost.get_usage":
            return [
                (
                    "ce",
                    "get_cost_and_usage",
                    {
                        **META,
                        "ResultsByTime": [
                            {
                                "Groups": [
                                    {
                                        "Keys": ["Synthetic compute"],
                                        "Metrics": {
                                            "UnblendedCost": {
                                                "Unit": "USD",
                                                "Amount": "1.84",
                                            }
                                        },
                                    },
                                ]
                            }
                        ],
                    },
                    {
                        "TimePeriod": {"Start": "2026-11-21", "End": "2026-12-01"},
                        "Granularity": "MONTHLY",
                        "Metrics": ["UnblendedCost"],
                        "Filter": {
                            "Dimensions": {"Key": "LINKED_ACCOUNT", "Values": [ACCOUNT]}
                        },
                        "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}],
                    },
                )
            ]
        case _:
            raise AssertionError("Unexpected test fixture.")


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("aws.ec2.list_instances", {"region": REGION}),
        (
            "aws.ec2.reboot_instance",
            {"instance_id": INSTANCE, "reason": "Synthetic remediation"},
        ),
        (
            "aws.cloudwatch.get_metrics",
            {"instance_id": INSTANCE, "metric": "CPUUtilization", "window_minutes": 10},
        ),
        (
            "aws.cloudwatch.query_demo_logs",
            {"log_group_alias": "demo-logs", "window_minutes": 10},
        ),
        ("aws.s3.inspect_bucket", {"bucket_alias": "demo-bucket"}),
        ("aws.iam.inspect_demo_role", {"role_alias": "demo-role"}),
        ("aws.cost.get_usage", {"days": 10}),
    ],
)
def test_fixed_aws_sdk_requests(tool: str, args: JSON) -> None:
    session = import_module("boto3").session.Session()
    stubber = import_module("botocore.stub").Stubber
    operations = expected_operations(tool)
    team, execution = uuid4(), uuid4()
    scope = Scope(team, execution, "sandbox", ACCOUNT, REGION, "scoped-tools", True)
    profile = profile_for(team)
    call = validate_call(tool, 1, args)
    policy = policy_for(profile, call, describe_only=False)
    credential = {
        "AccessKeyId": "D" * 20,
        "SecretAccessKey": "F" * 40,
        "SessionToken": "G" * 36,
        "Expiration": NOW + timedelta(minutes=15),
    }
    supplied: list[dict[str, str]] = []
    with ExitStack() as stack:
        clients = {}
        stubs = {}
        for service in {"sts", *(item[0] for item in operations)}:
            client = session.client(
                service,
                region_name="us-east-1" if service == "ce" else REGION,
                aws_access_key_id="A" * 20,
                aws_secret_access_key="B" * 40,
            )
            clients[service] = client
            stubs[service] = stack.enter_context(stubber(client))
        stubs["sts"].add_response(
            "assume_role",
            {"Credentials": credential},
            {
                "RoleArn": ROLE,
                "RoleSessionName": f"agentops-{execution.hex}",
                "SourceIdentity": str(execution),
                "DurationSeconds": 900,
                "Tags": [{"Key": "AgentOpsTeam", "Value": str(team)}],
                "Policy": policy,
            },
        )
        for service, method, reply, parameters in operations:
            stubs[service].add_response(method, reply, parameters)

        def factory(
            service: str, region: str, supplied_credentials: dict[str, str]
        ) -> object:
            assert region == ("us-east-1" if service == "ce" else REGION)
            if service != "sts":
                assert (
                    supplied_credentials["aws_access_key_id"]
                    == credential["AccessKeyId"]
                )
                supplied.append(supplied_credentials)
            return clients[service]

        with patch("tools.aws.real.datetime", wraps=datetime) as clock:
            clock.now.return_value = NOW
            adapter = AWSAdapter(ProfileConfig(profiles=[profile]), factory)
            result = adapter.execute(scope, call)
        assert result.provider_request_id == REQUEST
        assert supplied and all(not value for value in supplied)
        assert "synthetic-marker" not in json.dumps(result.data)
        for item in stubs.values():
            item.assert_no_pending_responses()
    configured = json.loads(policy)["Statement"]
    assert all(row["Effect"] == "Allow" for row in configured)
    assert all("*" not in row["Action"] for row in configured)
    if tool == "aws.ec2.reboot_instance":
        allowed = next(
            item for item in configured if item["Action"] == "ec2:RebootInstances"
        )
        assert allowed["Resource"].endswith(f":instance/{INSTANCE}")
        assert (
            allowed["Condition"]["StringEquals"]["ec2:ResourceTag/AgentOpsManaged"]
            == "true"
        )
        describe_only = policy_for(profile, call, describe_only=True)
        assert "ec2:RebootInstances" not in describe_only


def test_scope_and_managed_metadata_fail_before_effect() -> None:
    team = uuid4()
    profile = profile_for(team)
    scope = Scope(team, uuid4(), "sandbox", ACCOUNT, REGION, "scoped-tools", True)

    def no_client(service: str, region: str, credentials: dict[str, str]) -> object:
        raise AssertionError("Out-of-scope call reached the SDK.")

    adapter = AWSAdapter(ProfileConfig(profiles=[profile]), no_client)
    request = validate_call(
        "aws.s3.inspect_bucket", 1, {"bucket_alias": "unregistered"}
    )
    with pytest.raises(ScopeDenied):
        adapter.execute(scope, request)
    request = validate_call("aws.s3.inspect_bucket", 1, {"bucket_alias": "demo-bucket"})
    for altered in (
        replace(scope, team=uuid4()),
        replace(scope, sandbox=False),
        replace(scope, profile="other-role"),
    ):
        with pytest.raises(ScopeDenied):
            adapter.execute(altered, request)
    with pytest.raises(ScopeDenied):
        adapter.managed(instances(owner="000000000001"), profile)
    assert adapter.managed(instances(managed="false"), profile) == []


def test_expired_aws_assumption_never_reaches_tool() -> None:
    sdk = import_module("boto3").session.Session()
    sts = sdk.client(
        "sts",
        region_name=REGION,
        aws_access_key_id="A" * 20,
        aws_secret_access_key="B" * 40,
    )
    stubber = import_module("botocore.stub").Stubber
    team = uuid4()
    profile = profile_for(team)
    scope = Scope(team, uuid4(), "sandbox", ACCOUNT, REGION, "scoped-tools", True)

    def only_sts(service: str, region: str, credentials: dict[str, str]) -> object:
        assert service == "sts" and not credentials
        return sts

    with (
        stubber(sts) as responses,
        patch("tools.aws.real.datetime", wraps=datetime) as clock,
    ):
        responses.add_response(
            "assume_role",
            {
                "Credentials": {
                    "AccessKeyId": "D" * 20,
                    "SecretAccessKey": "F" * 40,
                    "SessionToken": "G" * 36,
                    "Expiration": NOW,
                },
            },
        )
        clock.now.return_value = NOW
        adapter = AWSAdapter(ProfileConfig(profiles=[profile]), only_sts)
        with pytest.raises(ScopeDenied, match="expires"):
            adapter.execute(
                scope, validate_call("aws.ec2.list_instances", 1, {"region": REGION})
            )
        responses.assert_no_pending_responses()
