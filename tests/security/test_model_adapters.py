import json
from typing import Any

import httpx
import pytest
from agentops_domain.runner import ToolCall
from agentops_domain.tools import CATALOG, JSON
from agentops_models.adapters import (
    Bedrock,
    Fake,
    InvalidOutput,
    OpenAICompatible,
    Prompt,
    ProviderUnavailable,
)

PROMPT = Prompt(
    "Inspect safely", "Synthetic task", (CATALOG["aws.ec2.list_instances"],)
)


def test_real_wire_adapters_have_identical_typed_tool_output() -> None:
    def chat(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://fixture.invalid/v1/chat/completions"
        body = json.loads(request.content)
        assert (
            body["max_completion_tokens"] == 50 and body["parallel_tool_calls"] is False
        )
        assert request.extensions["timeout"]["read"] <= 2.0
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "tool_calls": [
                                {
                                    "function": {
                                        "name": "tool_1",
                                        "arguments": '{"region":"eu-west-2"}',
                                    }
                                }
                            ]
                        },
                    }
                ],
                "usage": {"prompt_tokens": 20, "completion_tokens": 8},
            },
        )

    class StubBedrock:
        def converse(self, **request: Any) -> JSON:
            assert request["modelId"] == "approved-bedrock"
            assert request["inferenceConfig"] == {"maxTokens": 50}
            assert "endpoint_url" not in request
            return {
                "stopReason": "tool_use",
                "output": {
                    "message": {
                        "content": [
                            {
                                "toolUse": {
                                    "name": "tool_1",
                                    "input": {"region": "eu-west-2"},
                                }
                            }
                        ]
                    }
                },
                "usage": {"inputTokens": 20, "outputTokens": 8},
            }

    first = OpenAICompatible(
        "https://fixture.invalid/v1",
        "https://fixture.invalid",
        "synthetic-fixture",
        httpx.MockTransport(chat),
    ).complete("approved-openai", PROMPT, 50, 8)
    second = Bedrock(lambda seconds: StubBedrock()).complete(
        "approved-bedrock", PROMPT, 50, 8
    )
    fake = Fake().complete(
        "demo-v1", Prompt("Inspect safely", "synthetic:propose", PROMPT.tools), 50, 8
    )
    assert (
        first == second
        and first.decision == fake.decision
        and isinstance(first.decision, ToolCall)
    )


def test_adapters_deny_untrusted_endpoint_unknown_usage_and_parallel_calls() -> None:
    with pytest.raises(ValueError):
        OpenAICompatible(
            "https://unexpected.invalid/v1",
            "https://fixture.invalid",
            "synthetic-fixture",
        )
    with pytest.raises(ValueError):
        Bedrock.regional("us-west-2", frozenset({"eu-west-2"}), 1)

    def bad(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 3, "completion_tokens": 2},
                "choices": [
                    {"finish_reason": "tool_calls", "message": {"tool_calls": [{}, {}]}}
                ],
            },
        )

    provider = OpenAICompatible(
        "https://fixture.invalid/v1",
        "https://fixture.invalid",
        "synthetic-fixture",
        httpx.MockTransport(bad),
    )
    with pytest.raises(InvalidOutput):
        provider.complete("approved", PROMPT, 20, 1)

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("synthetic timeout", request=request)

    timed = OpenAICompatible(
        "https://fixture.invalid/v1",
        "https://fixture.invalid",
        "synthetic-fixture",
        httpx.MockTransport(slow),
    )
    with pytest.raises(ProviderUnavailable):
        timed.complete("approved", PROMPT, 20, 1)
