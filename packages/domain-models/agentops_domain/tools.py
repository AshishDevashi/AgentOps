"""Fixed tool definitions and schema validation at the adapter boundary."""

from dataclasses import dataclass
from hashlib import sha256
from typing import Any, Literal

import rfc8785
from jsonschema import Draft202012Validator

JSON = dict[str, Any]
Risk = Literal["low", "medium", "high", "critical"]


def object_schema(properties: JSON, required: list[str] | None = None) -> JSON:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
    }


def integer(low: int, high: int) -> JSON:
    return {"type": "integer", "minimum": low, "maximum": high}


def string(pattern: str | None = None, maximum: int = 128) -> JSON:
    result: JSON = {"type": "string", "minLength": 1, "maxLength": maximum}
    if pattern is not None:
        result["pattern"] = pattern
    return result


def array(items: JSON, maximum: int) -> JSON:
    return {"type": "array", "items": items, "maxItems": maximum}


INSTANCE = string(r"^i-([0-9a-f]{8}|[0-9a-f]{17})$", 19)
ALIAS = string(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", 63)
REGION = {"type": "string", "enum": ["eu-west-2", "us-east-1", "us-west-2"]}
STATE = {
    "type": "string",
    "enum": [
        "pending",
        "running",
        "stopping",
        "stopped",
        "shutting-down",
        "terminated",
    ],
}
METRIC = {"type": "string", "enum": ["CPUUtilization", "StatusCheckFailed"]}
BOOL = {"type": "boolean"}


@dataclass(frozen=True)
class Tool:
    name: str
    risk: Risk
    input_schema: JSON
    output_schema: JSON
    version: int = 1

    def definition(self) -> JSON:
        return {
            "name": self.name,
            "version": self.version,
            "risk": self.risk,
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
        }

    @property
    def digest(self) -> bytes:
        return sha256(rfc8785.dumps(self.definition())).digest()


CATALOG = {
    item.name: item
    for item in (
        Tool(
            "aws.ec2.list_instances",
            "low",
            object_schema({"region": REGION, "state": STATE}, ["region"]),
            object_schema(
                {
                    "instances": array(
                        object_schema(
                            {
                                "id": INSTANCE,
                                "state": STATE,
                                "tags": object_schema(
                                    {"Name": string(), "AgentOpsManaged": string()}, []
                                ),
                            }
                        ),
                        100,
                    )
                }
            ),
        ),
        Tool(
            "aws.cloudwatch.get_metrics",
            "low",
            object_schema(
                {
                    "instance_id": INSTANCE,
                    "metric": METRIC,
                    "window_minutes": integer(5, 60),
                }
            ),
            object_schema(
                {
                    "points": array(
                        object_schema(
                            {
                                "timestamp": string(
                                    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", 20
                                ),
                                "value": {"type": "number", "minimum": 0},
                            }
                        ),
                        60,
                    )
                }
            ),
        ),
        Tool(
            "aws.cloudwatch.query_demo_logs",
            "medium",
            object_schema({"log_group_alias": ALIAS, "window_minutes": integer(5, 30)}),
            object_schema({"lines": array(string(maximum=1024), 50)}),
        ),
        Tool(
            "aws.s3.inspect_bucket",
            "low",
            object_schema({"bucket_alias": ALIAS}),
            object_schema(
                {
                    "block_public_acls": BOOL,
                    "ignore_public_acls": BOOL,
                    "block_public_policy": BOOL,
                    "restrict_public_buckets": BOOL,
                }
            ),
        ),
        Tool(
            "aws.iam.inspect_demo_role",
            "medium",
            object_schema({"role_alias": ALIAS}),
            object_schema(
                {
                    "inline_policy_count": integer(0, 10),
                    "has_permissions_boundary": BOOL,
                }
            ),
        ),
        Tool(
            "aws.cost.get_usage",
            "low",
            object_schema({"days": integer(1, 30)}),
            object_schema(
                {
                    "services": array(
                        object_schema(
                            {
                                "service": string(),
                                "cost_microusd": integer(0, 2147483647),
                            }
                        ),
                        100,
                    )
                }
            ),
        ),
        Tool(
            "aws.ec2.reboot_instance",
            "high",
            object_schema({"instance_id": INSTANCE, "reason": string(maximum=256)}),
            object_schema({"request_id": string(r"^[0-9a-f]{32}$", 32)}),
        ),
    )
}


class ToolValidationError(ValueError):
    """A catalog, input, or output boundary rejected the request."""


@dataclass(frozen=True)
class ValidatedCall:
    tool: Tool
    arguments: JSON
    digest: bytes


def _valid(schema: JSON, payload: JSON, limit: int) -> bytes:
    try:
        normalized = rfc8785.dumps(payload)
    except (ValueError, TypeError):
        raise ToolValidationError("Tool data must be canonical JSON.") from None
    if len(normalized) > limit or not Draft202012Validator(schema).is_valid(payload):
        raise ToolValidationError("Tool data failed its versioned schema.")
    return normalized


def validate_call(name: str, version: int, arguments: JSON) -> ValidatedCall:
    tool = CATALOG.get(name)
    if tool is None or type(version) is not int or version != tool.version:
        raise ToolValidationError("Unknown tool version.")
    normalized = _valid(tool.input_schema, arguments, 16384)
    return ValidatedCall(tool, arguments, sha256(tool.digest + normalized).digest())


def validate_result(tool: Tool, result: JSON) -> None:
    _valid(tool.output_schema, result, 65536)
