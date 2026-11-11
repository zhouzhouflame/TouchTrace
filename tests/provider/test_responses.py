"""Responses routing, vision/tool round trips and fail-closed parsing."""

import json
from copy import deepcopy

import httpx
import pytest

from touchtrace.common.provider_errors import (
    ProviderPermanentError,
    ProviderTransientError,
)
from touchtrace.contract.dto import (
    AssistantMessage,
    FinishReason,
    ImageBlock,
    SystemMessage,
    TextBlock,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)
from touchtrace.provider.chat.responses import (
    STATE_KEY,
    parse_response,
    response_history,
)
from touchtrace.provider.vendors.openai.chat import OpenAIChatProvider


@pytest.fixture(autouse=True)
def api_key(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")


def completion(output, **extra):
    return {
        "id": "resp_test",
        "model": "gpt-6.1-sol",
        "status": "completed",
        "output": output,
        **extra,
    }


def tool_item(arguments='{"actions":[]}', **extra):
    return {
        "id": "fc_test",
        "type": "function_call",
        "call_id": "call_test",
        "name": "sequence",
        "arguments": arguments,
        "status": "completed",
        **extra,
    }


def text_item(text="Finished"):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "phase": "final_answer",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


@pytest.mark.parametrize("model", ["gpt-6.1-sol", "gpt-6.1-sol-2026-09-29"])
async def test_responses_preserves_reasoning_phase_calls_and_camera_results(
    model, respx_mock
):
    first = completion(
        [
            {
                "id": "rs_test",
                "type": "reasoning",
                "summary": [],
                "encrypted_content": "opaque",
            },
            {**text_item("Executing the batch"), "phase": "commentary"},
            tool_item(
                '{"actions":[{"tool_name":"tap","arg":{"bbox":[0.1,0.1,0.2,0.2]}}]}'
            ),
        ],
        usage={
            "input_tokens": 100,
            "output_tokens": 25,
            "input_tokens_details": {"cached_tokens": 20, "cache_write_tokens": 3},
            "output_tokens_details": {"reasoning_tokens": 7},
        },
    )
    route = respx_mock.post("https://api.openai.com/v1/responses").mock(
        side_effect=[
            httpx.Response(200, json=first),
            httpx.Response(200, json=completion([text_item()])),
        ]
    )
    provider = OpenAIChatProvider(model)
    image = ImageBlock("image/jpeg", "IMAGE")
    history = [
        SystemMessage("Operate the phone"),
        UserMessage([TextBlock("Task"), image]),
    ]
    tools = [
        {
            "name": "sequence",
            "input_schema": {
                "type": "object",
                "properties": {"actions": {"type": "array"}},
                "required": ["actions"],
            },
        }
    ]
    try:
        reply = await provider.chat(history, tools, thinking="off")
        assert reply.finish_reason == FinishReason.TOOL_CALLS
        assert reply.tool_calls[0].id == "call_test"
        assert reply.content == "Executing the batch" and "opaque" not in reply.content
        assert reply.usage.prompt_tokens == 100 and reply.usage.cached_tokens == 20
        assert (
            reply.usage.cache_creation_tokens == 3 and reply.usage.reasoning_tokens == 7
        )
        result = ToolResultMessage("call_test", [TextBlock("Batch complete"), image])
        final = await provider.chat([*history, reply, result], tools, thinking="high")
        assert final.finish_reason == FinishReason.STOP
    finally:
        await provider.aclose()
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == model
    assert body["store"] is False and body["reasoning"] == {"effort": "low"}
    assert body["tools"][0]["name"] == "sequence"
    assert body["tools"][0]["strict"] is False
    assert "function" not in body["tools"][0]
    assert body["input"][1]["content"][1] == {
        "type": "input_image",
        "image_url": "data:image/jpeg;base64,IMAGE",
    }
    assert "cache_control" not in json.dumps(body)
    followup = json.loads(route.calls[1].request.content)
    assert followup["reasoning"] == {"effort": "high"}
    assert followup["input"][2:5] == first["output"]
    assert followup["input"][-1] == {
        "type": "function_call_output",
        "call_id": "call_test",
        "output": [
            {"type": "input_text", "text": "Batch complete"},
            {"type": "input_image", "image_url": "data:image/jpeg;base64,IMAGE"},
        ],
    }
    assert first["output"][0]["encrypted_content"] == "opaque"


@pytest.mark.parametrize(
    "status,details,expected",
    [
        ("incomplete", {"reason": "max_output_tokens"}, FinishReason.LENGTH),
        ("incomplete", {"reason": "content_filter"}, FinishReason.CONTENT_FILTER),
        ("failed", None, FinishReason.ERROR),
        ("cancelled", None, FinishReason.ERROR),
        ("in_progress", None, FinishReason.ERROR),
    ],
)
def test_unfinished_responses_never_expose_partial_actions(status, details, expected):
    reply = parse_response(
        completion(
            [tool_item('{"actions":[')], status=status, incomplete_details=details
        ),
        "gpt-6.1-sol",
    )
    assert reply.finish_reason == expected
    assert reply.tool_calls == []


def test_refusal_is_not_a_successful_completion():
    raw = completion(
        [{**text_item(), "content": [{"type": "refusal", "refusal": "Cannot do that"}]}]
    )
    reply = parse_response(raw, "gpt-6.1-sol")
    assert reply.finish_reason == FinishReason.CONTENT_FILTER
    assert reply.content == "Cannot do that"


@pytest.mark.parametrize(
    "output",
    [
        None,
        [],
        [None],
        [{"type": "message", "content": None}],
        [{"type": "computer_call"}],
        [tool_item(), tool_item()],
        [tool_item(call_id=None)],
        [tool_item(name=[])],
        [tool_item(arguments={})],
        [tool_item(status="in_progress")],
    ],
)
def test_malformed_responses_fail_before_any_call_can_dispatch(output):
    with pytest.raises(ProviderTransientError):
        parse_response(completion(output), "gpt-6.1-sol")


def test_malformed_arguments_are_preserved_for_pre_dispatch_correction():
    reply = parse_response(completion([tool_item('{"actions":[')]), "gpt-6.1-sol")
    assert reply.tool_calls[0].arguments == {"_malformed_json": '{"actions":['}
    result = ToolResultMessage(
        "call_test", "NOT EXECUTED: invalid arguments", is_error=True
    )
    wire = response_history([reply, result], "gpt-6.1-sol")
    assert wire[0]["arguments"] == '{"actions":['
    assert wire[1]["call_id"] == "call_test" and wire[1]["output"].startswith(
        "Tool error:"
    )


def test_opaque_items_are_copied_and_not_replayed_to_another_model():
    raw = completion([tool_item()])
    reply = parse_response(raw, "gpt-6.1-sol")
    wire = response_history([reply], "gpt-6.1-sol")
    wire[0]["arguments"] = "changed"
    assert reply.vendor_extra[STATE_KEY]["output"] == raw["output"]
    other = response_history([reply], "another-model")
    assert "id" not in other[0]  # no opaque provider state in the fallback
    assert other[0]["call_id"] == "call_test"


def test_fallback_history_keeps_function_pairing_and_image_errors():
    reply = AssistantMessage(
        "A plan",
        [ToolCall("c", "tap", {"bbox": [0.1, 0.1, 0.2, 0.2]})],
        FinishReason.TOOL_CALLS,
    )
    result = ToolResultMessage(
        "c", [TextBlock("Camera failed"), ImageBlock("image/png", "PNG")], is_error=True
    )
    history = [UserMessage("task"), reply, result]
    original = deepcopy(history)
    wire = response_history(history, "gpt-6.1-sol")
    assert wire[1] == {"role": "assistant", "content": "A plan"}
    assert wire[2]["call_id"] == wire[3]["call_id"] == "c"
    assert wire[3]["output"][0]["text"].startswith("Tool error")
    assert history == original


@pytest.mark.parametrize(
    "status,error",
    [
        (400, ProviderPermanentError),
        (403, ProviderPermanentError),
        (429, ProviderTransientError),
        (500, ProviderTransientError),
    ],
)
async def test_api_errors_are_surfaced_without_retry(status, error, respx_mock):
    route = respx_mock.post("https://api.openai.com/v1/responses").mock(
        return_value=httpx.Response(status, json={"error": {"message": "failure"}})
    )
    provider = OpenAIChatProvider("gpt-6.1-sol")
    try:
        with pytest.raises(error, match=f"HTTP {status}"):
            await provider.chat([UserMessage("task")], [])
    finally:
        await provider.aclose()
    assert route.call_count == 1


async def test_default_effort_and_text_only_requests_keep_api_default(respx_mock):
    route = respx_mock.post("https://api.openai.com/v1/responses").mock(
        return_value=httpx.Response(200, json=completion([text_item()]))
    )
    provider = OpenAIChatProvider("gpt-6.1-sol")
    try:
        await provider.chat([UserMessage("hi")], [])
    finally:
        await provider.aclose()
    body = json.loads(route.calls.last.request.content)
    assert "reasoning" not in body and "tools" not in body


async def test_non_json_response_is_not_treated_as_a_completed_action(respx_mock):
    respx_mock.post("https://api.openai.com/v1/responses").mock(
        return_value=httpx.Response(200, text="gateway error")
    )
    provider = OpenAIChatProvider("gpt-6.1-sol")
    try:
        with pytest.raises(ProviderTransientError, match="non-JSON"):
            await provider.chat([UserMessage("hi")], [])
    finally:
        await provider.aclose()
