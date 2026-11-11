"""Memory retention and context boundaries independent of phone hardware."""

import pytest

from touchtrace.agent.task_memory import ItemMemory, NoChangeGuard, compact_history
from touchtrace.contract.dto import (
    AssistantMessage,
    FinishReason,
    SystemMessage,
    ToolCall,
    ToolResultMessage,
    UserMessage,
)


def history():
    rows = [
        SystemMessage("rules"),
        UserMessage("ORIGINAL GOAL"),
        UserMessage("memory slot"),
    ]
    for index in range(10):
        rows.extend(
            [
                AssistantMessage(
                    f"Note {index}",
                    [ToolCall(str(index), "peek", {})],
                    FinishReason.TOOL_CALLS,
                ),
                ToolResultMessage(str(index), "screen " * 200),
            ]
        )
    return rows


def test_small_context_is_retained_without_fixed_turn_trimming():
    rows = history()
    before = list(rows)
    assert compact_history(rows, {}, prompt_tokens=500, budget=2000) is None
    assert rows == before


def test_compaction_keeps_goal_memory_and_entire_tool_pairs():
    rows = history()
    result = compact_history(
        rows, {"completed_steps": ["Product 1 read"]}, prompt_tokens=25000, budget=24000
    )
    assert result["trigger_source"] == "provider_prompt_tokens"
    assert rows[1].content == "ORIGINAL GOAL"
    assert "Product 1 read" in rows[2].content
    calls = [
        c.id
        for row in rows
        if isinstance(row, AssistantMessage)
        for c in row.tool_calls
    ]
    results = [row.tool_call_id for row in rows if isinstance(row, ToolResultMessage)]
    assert calls == results == ["6", "7", "8", "9"]


def test_character_estimate_is_explicit_when_provider_has_no_usage():
    rows = history()
    result = compact_history(rows, {}, prompt_tokens=0, budget=2000)
    assert result["trigger_source"] == "conservative_character_estimate"


def test_model_progress_and_executor_evidence_are_separate():
    memory = ItemMemory.create({}, {"attempt": 2})
    memory.observe("current.png", 100)
    memory.update(
        {
            "completed_steps": ["Started playback"],
            "remaining_steps": [],
            "current_state": "Playing",
            "facts": [],
        }
    )
    assert memory.state["progress_source"] == "model_interpretation"
    assert memory.state["progress_evidence"]["reference"] == "current.png"
    memory.fail("Hardware disconnected")
    assert memory.state["completed_steps"] == ["Started playback"]


def test_progress_has_bounded_size():
    memory = ItemMemory.create({}, {})
    with pytest.raises(ValueError, match="400"):
        memory.update(
            {
                "completed_steps": ["x" * 401],
                "remaining_steps": [],
                "current_state": "",
                "facts": [],
            }
        )


def test_batch_cannot_bypass_blocked_target_but_never_accumulates_false_misses():
    guard = NoChangeGuard()
    args = {"bbox": [0.1, 0.1, 0.2, 0.2]}
    batch = {"actions": [{"tool_name": "tap", "arg": args["bbox"]}]}
    for _ in range(5):
        guard.record("sequence", batch, "screen: no visible change")
    assert not guard.blocked("tap", args)
    for _ in range(3):
        guard.record("tap", args, "screen: no visible change")
    assert guard.blocked("sequence", batch)
    guard.record("tap", args, "screen: changed")
    assert not guard.blocked("tap", args)
