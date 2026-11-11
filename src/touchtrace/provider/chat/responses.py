"""Stateless OpenAI Responses adapter for models requiring it for tools.

Public text/actions use the shared DTOs. Original output items (including
encrypted reasoning and assistant phase) stay opaque and are replayed in order.
Camera images remain in the caller's history so stale frames can be retired.
"""

import json
from copy import deepcopy
from typing import Any, assert_never

import httpx

from touchtrace.common.provider_errors import (
    ProviderPermanentError,
    ProviderTransientError,
)
from touchtrace.contract.dto import (
    AssistantMessage,
    ContentBlock,
    FinishReason,
    ImageBlock,
    Message,
    SystemMessage,
    TextBlock,
    Thinking,
    ToolCall,
    ToolResultMessage,
    Usage,
    UserMessage,
)
from touchtrace.contract.turn import TurnMetadata
from touchtrace.provider.chat.base import BaseChatProvider, token_count
from touchtrace.provider.chat.wire import turn_metadata_message

STATE_KEY = "openai_responses"


def response_content(content: str | list[ContentBlock]) -> str | list[dict]:
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if isinstance(block, TextBlock):
            parts.append({"type": "input_text", "text": block.text})
        elif isinstance(block, ImageBlock):
            parts.append(
                {
                    "type": "input_image",
                    "image_url": f"data:{block.media_type};base64,{block.data_b64}",
                }
            )
        else:
            assert_never(block)
    return parts or ""


def response_history(
    history: list[Message], model: str, *, metadata: TurnMetadata | None = None
) -> list[dict]:
    if metadata is not None:
        history = [*history, turn_metadata_message(metadata)]
    result: list[dict] = []
    for message in history:
        if isinstance(message, SystemMessage):
            result.append({"role": "system", "content": message.content})
        elif isinstance(message, UserMessage):
            result.append(
                {"role": "user", "content": response_content(message.content)}
            )
        elif isinstance(message, ToolResultMessage):
            output = response_content(message.content)
            if message.is_error:
                if isinstance(output, str):
                    output = "Tool error: " + output
                else:
                    output = [
                        {
                            "type": "input_text",
                            "text": "Tool error; this call was not successful.",
                        },
                        *output,
                    ]
            result.append(
                {
                    "type": "function_call_output",
                    "call_id": message.tool_call_id,
                    "output": output,
                }
            )
        elif isinstance(message, AssistantMessage):
            state = message.vendor_extra.get(STATE_KEY, {})
            if (
                isinstance(state, dict)
                and state.get("model") == model
                and isinstance(state.get("output"), list)
            ):
                result.extend(deepcopy(state["output"]))
                continue
            if message.content:
                result.append({"role": "assistant", "content": message.content})
            result.extend(
                {
                    "type": "function_call",
                    "call_id": call.id,
                    "name": call.name,
                    "arguments": json.dumps(call.arguments, ensure_ascii=False),
                }
                for call in message.tool_calls
            )
        else:
            assert_never(message)
    return result


def response_usage(raw: dict) -> Usage:
    usage = raw.get("usage")
    if not isinstance(usage, dict):
        return Usage()
    inputs = usage.get("input_tokens_details")
    outputs = usage.get("output_tokens_details")
    inputs = inputs if isinstance(inputs, dict) else {}
    outputs = outputs if isinstance(outputs, dict) else {}
    return Usage(
        prompt_tokens=token_count(usage.get("input_tokens")),
        completion_tokens=token_count(usage.get("output_tokens")),
        cached_tokens=token_count(inputs.get("cached_tokens")),
        cache_creation_tokens=token_count(inputs.get("cache_write_tokens")),
        reasoning_tokens=token_count(outputs.get("reasoning_tokens")),
    )


def parse_response(raw: dict, model: str) -> AssistantMessage:
    if not isinstance(raw, dict) or raw.get("status") not in {
        "completed",
        "incomplete",
        "failed",
        "cancelled",
        "queued",
        "in_progress",
    }:
        raise ProviderTransientError(
            "invalid Responses reply: missing or unknown status"
        )
    identity: dict[str, Any] = {
        "usage": response_usage(raw),
        "response_id": str(raw.get("id") or ""),
        "response_model": str(raw.get("model") or ""),
        "raw": raw,
    }
    if raw["status"] != "completed":
        details = raw.get("incomplete_details") or {}
        reason = details.get("reason") if isinstance(details, dict) else None
        finish = FinishReason.ERROR
        if raw["status"] == "incomplete":
            finish = (
                FinishReason.CONTENT_FILTER
                if reason == "content_filter"
                else FinishReason.LENGTH
            )
        # Never expose partial calls from an unfinished response to execution.
        return AssistantMessage("", [], finish, **identity)
    output = raw.get("output")
    if not isinstance(output, list):
        raise ProviderTransientError("invalid Responses reply: output must be a list")
    texts: list[str] = []
    calls: list[ToolCall] = []
    refused = False
    for item in output:
        if not isinstance(item, dict):
            raise ProviderTransientError(
                "invalid Responses reply: malformed output item"
            )
        kind = item.get("type")
        if kind == "reasoning":
            continue
        if item.get("status") not in (None, "completed"):
            raise ProviderTransientError(
                "invalid Responses reply: unfinished output item"
            )
        if kind == "message":
            content = item.get("content")
            if not isinstance(content, list):
                raise ProviderTransientError(
                    "invalid Responses reply: malformed message content"
                )
            for part in content:
                if not isinstance(part, dict):
                    raise ProviderTransientError(
                        "invalid Responses reply: malformed content part"
                    )
                if part.get("type") == "output_text" and isinstance(
                    part.get("text"), str
                ):
                    texts.append(part["text"])
                elif part.get("type") == "refusal" and isinstance(
                    part.get("refusal"), str
                ):
                    refused = True
                    texts.append(part["refusal"])
                else:
                    raise ProviderTransientError(
                        "invalid Responses reply: unsupported content part"
                    )
        elif kind == "function_call":
            ident, name, arguments = (
                item.get("call_id"),
                item.get("name"),
                item.get("arguments"),
            )
            if (
                not isinstance(ident, str)
                or not ident
                or not isinstance(name, str)
                or not name
                or not isinstance(arguments, str)
            ):
                raise ProviderTransientError(
                    "invalid Responses reply: malformed function call"
                )
            if any(call.id == ident for call in calls):
                raise ProviderTransientError(
                    "invalid Responses reply: duplicate call_id"
                )
            try:
                args = json.loads(arguments)
                if not isinstance(args, dict):
                    args = {"_raw": args}
            except json.JSONDecodeError:
                args = {"_malformed_json": arguments}
            calls.append(ToolCall(ident, name, args))
        else:
            raise ProviderTransientError(
                f"invalid Responses reply: unsupported output type {kind!r}"
            )
    if not texts and not calls:
        raise ProviderTransientError(
            "invalid Responses reply: no text or function calls"
        )
    finish = (
        FinishReason.CONTENT_FILTER
        if refused
        else FinishReason.TOOL_CALLS
        if calls
        else FinishReason.STOP
    )
    return AssistantMessage(
        "\n".join(texts),
        calls,
        finish,
        vendor_extra={STATE_KEY: {"model": model, "output": deepcopy(output)}},
        **identity,
    )


async def chat_responses(
    provider: BaseChatProvider,
    history: list[Message],
    tools: list[dict],
    *,
    metadata: TurnMetadata | None = None,
    thinking: Thinking | None = None,
) -> AssistantMessage:
    payload: dict = {
        "model": provider.model,
        "input": provider.serialize_history(history, metadata=metadata),
        "store": False,
    }
    if thinking is not None:
        payload["reasoning"] = {"effort": "low" if thinking == "off" else thinking}
    if tools:
        payload["tools"] = [
            {
                "type": "function",
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("input_schema")
                or {"type": "object", "properties": {}},
                "strict": False,
            }
            for tool in tools
        ]
        payload["tool_choice"] = "auto"
    try:
        response = await provider._client.post("/responses", json=payload)
    except (httpx.TransportError, httpx.TimeoutException) as error:
        raise ProviderTransientError(
            f"Responses transport: {type(error).__name__}: {error}"
        ) from error
    if response.status_code == 429 or response.status_code >= 500:
        raise ProviderTransientError(
            f"HTTP {response.status_code}: {response.text[:500]}"
        )
    if response.status_code >= 400:
        raise ProviderPermanentError(
            f"HTTP {response.status_code}: {response.text[:500]}"
        )
    try:
        raw = response.json()
    except ValueError as error:
        raise ProviderTransientError("Responses returned non-JSON content") from error
    return parse_response(raw, provider.model)
