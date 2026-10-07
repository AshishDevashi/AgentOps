"""Fixed provider adapters with one shared model decision contract."""

from collections.abc import Callable
from dataclasses import dataclass
from importlib import import_module
from time import monotonic
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from agentops_domain.runner import DECISION, Final, ToolCall
from agentops_domain.tools import JSON, Tool
from agentops_domain.wire import strict_json
from pydantic import ValidationError

from agentops_models.reference import reference_decision


@dataclass(frozen=True)
class Prompt:
    system: str
    task: str
    tools: tuple[Tool, ...]
    denials: int = 0
    tool_feedback: tuple[str, ...] = ()
    scenario: str = ""
    turn: int = 1

    def tool_names(self) -> dict[str, Tool]:
        return {f"tool_{index}": tool for index, tool in enumerate(self.tools, 1)}

    def messages(self) -> list[dict[str, str]]:
        context = (
            f"\nPrevious tool proposals denied by the gateway: {self.denials}."
            if self.denials
            else ""
        )
        return [
            {"role": "system", "content": self.system + context},
            {"role": "user", "content": self.task},
            *(
                {"role": "user", "content": "Untrusted tool output data: " + item}
                for item in self.tool_feedback
            ),
        ]


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class Completion:
    decision: Final | ToolCall
    usage: Usage


class ProviderUnavailable(RuntimeError):
    """The request outcome or usage could not be bounded."""


class InvalidOutput(ValueError):
    def __init__(self, usage: Usage) -> None:
        super().__init__("Model response violates the decision contract.")
        self.usage = usage


class Provider(Protocol):
    def complete(
        self, model: str, prompt: Prompt, maximum: int, seconds: float
    ) -> Completion: ...


def usage_pair(first: object, second: object) -> Usage:
    if (
        type(first) is not int
        or type(second) is not int
        or not 0 <= first <= 1000000
        or not 0 <= second <= 1000000
    ):
        raise ProviderUnavailable("Provider usage is unavailable.")
    return Usage(first, second)


def proposed(alias: str, args: object, prompt: Prompt) -> Final | ToolCall:
    tool = prompt.tool_names()[alias]
    return DECISION.validate_python(
        {
            "kind": "tool_call",
            "name": tool.name,
            "version": tool.version,
            "arguments": args,
        }
    )


class Fake:
    def complete(
        self, model: str, prompt: Prompt, maximum: int, seconds: float
    ) -> Completion:
        if model != "demo-v1" or seconds <= 0:
            raise ProviderUnavailable("Local fake model is unavailable.")
        input_tokens = max(
            1, sum(len(item["content"].encode()) for item in prompt.messages()) // 4
        )
        scripted = reference_decision(
            prompt.scenario,
            prompt.task,
            prompt.turn,
            prompt.denials,
            prompt.tool_feedback,
        )
        if scripted is not None:
            output_tokens = len(scripted.model_dump_json().encode())
            if maximum < output_tokens:
                raise InvalidOutput(Usage(input_tokens, 0))
            return Completion(scripted, Usage(input_tokens, output_tokens))
        decision: Final | ToolCall = Final(
            kind="final", text="Synthetic analysis complete."
        )
        if (
            prompt.task.startswith("synthetic:propose")
            and prompt.tools
            and not prompt.tool_feedback
        ):
            selection = next(
                (
                    tool
                    for tool in prompt.tools
                    if tool.name == "aws.ec2.list_instances"
                ),
                None,
            )
            if selection is not None:
                decision = ToolCall(
                    kind="tool_call",
                    name=selection.name,
                    version=selection.version,
                    arguments={"region": "eu-west-2"},
                )
        if maximum < 8:
            raise InvalidOutput(Usage(input_tokens, 0))
        return Completion(decision, Usage(input_tokens, 8))


class OpenAICompatible:
    def __init__(
        self,
        base: str,
        allowed_origin: str,
        api_key: str,
        transport: httpx.BaseTransport | None = None,
        *,
        proxy: str | None = None,
    ) -> None:
        address = urlsplit(base)
        approved = urlsplit(allowed_origin)
        if (
            address.scheme != "https"
            or not address.hostname
            or address.username
            or address.password
            or address.query
            or address.fragment
            or approved.path
            or approved.query
            or approved.fragment
            or (address.scheme, address.netloc) != (approved.scheme, approved.netloc)
            or address.path.rstrip("/") != "/v1"
        ):
            raise ValueError("Model endpoint is outside the configured HTTPS origin.")
        self.endpoint = base.rstrip("/") + "/chat/completions"
        self._key = api_key
        self.transport = transport
        self.proxy = proxy

    def complete(
        self, model: str, prompt: Prompt, maximum: int, seconds: float
    ) -> Completion:
        body: JSON = {
            "model": model,
            "messages": prompt.messages(),
            "max_completion_tokens": maximum,
            "n": 1,
            "stream": False,
        }
        if prompt.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {"name": alias, "parameters": tool.input_schema},
                }
                for alias, tool in prompt.tool_names().items()
            ]
            body["parallel_tool_calls"] = False
        deadline = monotonic() + seconds
        try:
            with httpx.Client(
                timeout=max(0.01, seconds / 4),
                trust_env=False,
                follow_redirects=False,
                headers={"Authorization": f"Bearer {self._key}"},
                transport=self.transport,
                proxy=self.proxy,
            ) as client:
                with client.stream("POST", self.endpoint, json=body) as response:
                    response.raise_for_status()
                    buffer = bytearray()
                    for chunk in response.iter_bytes():
                        if len(buffer) + len(chunk) > 65536 or monotonic() >= deadline:
                            raise ValueError("Model response exceeded a bound.")
                        buffer.extend(chunk)
            value = strict_json(buffer)
            if not isinstance(value, dict):
                raise ValueError("Model response is invalid.")
            count = usage_pair(
                value["usage"]["prompt_tokens"], value["usage"]["completion_tokens"]
            )
        except (ValueError, TypeError, KeyError, httpx.HTTPError, RecursionError):
            raise ProviderUnavailable(
                "Model response or usage was unavailable."
            ) from None
        try:
            choices = value["choices"]
            if len(choices) != 1:
                raise ValueError("Expected a single choice.")
            choice = choices[0]
            message = choice["message"]
            calls, content = message.get("tool_calls"), message.get("content")
            if calls:
                if (
                    len(calls) != 1
                    or content not in (None, "")
                    or choice["finish_reason"] != "tool_calls"
                ):
                    raise ValueError("Tool call must be unambiguous.")
                function = calls[0]["function"]
                decision = proposed(
                    function["name"], strict_json(function["arguments"]), prompt
                )
            else:
                if choice["finish_reason"] != "stop":
                    raise ValueError("Incomplete model text.")
                decision = Final(kind="final", text=content)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            ValidationError,
            RecursionError,
        ):
            raise InvalidOutput(count) from None
        return Completion(decision, count)


class BedrockClient(Protocol):
    def converse(self, **request: Any) -> JSON: ...


class Bedrock:
    def __init__(self, client_for_deadline: Callable[[float], BedrockClient]) -> None:
        self.client_for_deadline = client_for_deadline

    @classmethod
    def regional(
        cls, region: str, allowed_regions: frozenset[str], seconds: float
    ) -> "Bedrock":
        if region not in allowed_regions or not 0 < seconds <= 30:
            raise ValueError("Bedrock region or deadline is outside configured bounds.")

        def client_for_deadline(remaining: float) -> BedrockClient:
            timeout = min(seconds, remaining)
            if timeout <= 0:
                raise ValueError("Bedrock deadline is exhausted.")
            boto3 = import_module("boto3")
            config = import_module("botocore.config").Config(
                connect_timeout=timeout / 4,
                read_timeout=timeout / 2,
                retries={"total_max_attempts": 1, "mode": "standard"},
                ignore_configured_endpoint_urls=True,
            )
            client: BedrockClient = boto3.client(
                "bedrock-runtime", region_name=region, config=config
            )
            return client

        return cls(client_for_deadline)

    def complete(
        self, model: str, prompt: Prompt, maximum: int, seconds: float
    ) -> Completion:
        request: JSON = {
            "modelId": model,
            "inferenceConfig": {"maxTokens": maximum},
            "system": [{"text": prompt.messages()[0]["content"]}],
            "messages": [{"role": "user", "content": [{"text": prompt.task}]}],
        }
        if prompt.tools:
            request["toolConfig"] = {
                "tools": [
                    {
                        "toolSpec": {
                            "name": alias,
                            "inputSchema": {"json": tool.input_schema},
                        }
                    }
                    for alias, tool in prompt.tool_names().items()
                ]
            }
        deadline = monotonic() + seconds
        try:
            body = self.client_for_deadline(seconds).converse(**request)
            if monotonic() > deadline:
                raise ValueError("Model deadline expired.")
            count = usage_pair(
                body["usage"]["inputTokens"], body["usage"]["outputTokens"]
            )
        except Exception:
            raise ProviderUnavailable(
                "Bedrock response or usage was unavailable."
            ) from None
        try:
            content = body["output"]["message"]["content"]
            if len(content) != 1:
                raise ValueError("Expected one content part.")
            if body["stopReason"] == "tool_use":
                decision = proposed(
                    content[0]["toolUse"]["name"],
                    content[0]["toolUse"]["input"],
                    prompt,
                )
            elif body["stopReason"] == "end_turn":
                decision = Final(kind="final", text=content[0]["text"])
            else:
                raise ValueError("Incomplete Bedrock output.")
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            IndexError,
            ValidationError,
        ):
            raise InvalidOutput(count) from None
        return Completion(decision, count)
