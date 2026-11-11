"""Exercise language/tool execution without touching hardware or a vendor API."""

import asyncio
import base64
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import cv2
import httpx
import numpy as np
import pytest

from touchtrace.agent import huawei_task as runner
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


def reply(name, args=None, *, finish=FinishReason.TOOL_CALLS):
    return AssistantMessage("", [ToolCall(name + "-id", name, args or {})], finish)


def completed():
    return reply(
        "finish_task", {"status": "completed", "summary": "Requested screen is visible"}
    )


def progress():
    return reply(
        "update_progress",
        {
            "completed_steps": ["Opened first product"],
            "remaining_steps": ["Read second product"],
            "current_state": "First detail page is visible",
            "facts": ["No login was needed"],
        },
    )


def verification_reply(status="passed"):
    return reply(
        "report_verification",
        {
            "checks": [
                {"index": 0, "status": status, "evidence": "Visible test evidence"}
            ]
        },
    )


@pytest.fixture
def rig(mocker):
    _, encoded = cv2.imencode(".png", np.zeros((64, 64, 3), dtype=np.uint8))
    frame = [
        {"type": "text", "text": "Current screen"},
        {
            "type": "image",
            "mime_type": "image/png",
            "data": base64.b64encode(encoded).decode(),
        },
    ]
    mcp = SimpleNamespace(
        call_tool=AsyncMock(return_value=frame),
        list_tools=AsyncMock(
            return_value=[
                {"name": name, "description": name, "input_schema": {"type": "object"}}
                for name in runner.ALLOWED_TOOLS
            ]
        ),
    )

    class Context:
        async def __aenter__(self):
            return mcp

        async def __aexit__(self, *args):
            return False

    mocker.patch.object(runner, "McpClient", return_value=Context())
    status = {
        "ready": True,
        "phone_capabilities": {
            "profile": "huawei",
            "verified": {"home_screen": True, "go_back": True, "recent_apps": True},
        },
    }
    read = mocker.patch.object(
        runner, "read_status", new=AsyncMock(return_value=status)
    )
    provider = SimpleNamespace(chat=AsyncMock(), aclose=AsyncMock())
    factory = mocker.patch.object(runner, "make_chat_provider", return_value=provider)
    return SimpleNamespace(
        mcp=mcp,
        provider=provider,
        factory=factory,
        read=read,
        frame=frame,
        status=status,
    )


async def run(rig, tmp_path, **kwargs):
    return await runner.run_task(
        "Open settings",
        "qwen/test-model",
        "http://127.0.0.1:8048",
        directory=tmp_path,
        emit=lambda text: None,
        **kwargs,
    )


@pytest.mark.asyncio
async def test_executes_model_action_then_records_visible_completion(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("tap", {"bbox": [0.7, 0.7, 0.8, 0.8]}),
        completed(),
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 1
    assert [call.args[0] for call in rig.mcp.call_tool.call_args_list] == [
        "peek",
        "tap",
    ]
    assert len(list(tmp_path.glob("*.png"))) == 2
    assert json.loads((tmp_path / "result.json").read_text())["status"] == "completed"
    rig.provider.aclose.assert_awaited_once()


@pytest.mark.asyncio
async def test_blocked_report_returns_control_to_agent(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("finish_task", {"status": "blocked", "summary": "Screenshot editor appeared"}),
        reply("go_back"),
        completed(),
    ]
    report = await run(rig, tmp_path, max_steps=5)
    assert report.status == "completed" and report.steps == 2
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", "go_back"]


@pytest.mark.asyncio
async def test_persistent_obstacle_uses_only_configured_budget(rig, tmp_path):
    rig.provider.chat.return_value = reply(
        "finish_task", {"status": "blocked", "summary": "Need another approach"}
    )
    report = await run(rig, tmp_path, max_steps=7)
    assert report.status == "limit" and report.steps == 7
    assert rig.provider.chat.await_count == 7


@pytest.mark.asyncio
async def test_four_parameter_repairs_can_still_recover(rig, tmp_path):
    rig.provider.chat.side_effect = [
        *[reply("swipe", {"bbox": [0.5, 0.5], "direction": "left"}) for _ in range(4)],
        reply("swipe", {"bbox": [0.4, 0.4, 0.5, 0.5], "direction": "left"}),
        completed(),
    ]
    report = await run(rig, tmp_path, max_steps=8)
    assert report.status == "completed" and report.steps == 5
    assert rig.mcp.call_tool.await_count == 2


@pytest.mark.asyncio
async def test_progress_updates_have_no_separate_twelve_update_limit(rig, tmp_path):
    rig.provider.chat.side_effect = [*[progress() for _ in range(13)], completed()]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 13


@pytest.mark.asyncio
async def test_tool_rejection_can_be_replanned(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]}),
        reply("peek"),
        reply("tap", {"bbox": [0.3, 0.3, 0.4, 0.4]}),
        completed(),
    ]
    rig.mcp.call_tool.side_effect = [
        rig.frame, runner.ToolExecutionError("target overlaps UI control"), rig.frame, rig.frame,
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 3
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", "tap", "peek", "tap"]


@pytest.mark.asyncio
async def test_completion_review_feedback_can_be_resolved(rig, tmp_path):
    rig.provider.chat.side_effect = [
        completed(), verification_reply("unknown"),
        reply("peek"), completed(), verification_reply("passed"),
    ]
    report = await run(rig, tmp_path, success_criteria=["Target page visible"])
    assert report.status == "completed" and report.steps == 2
    assert report.metrics["verification_calls"] == 2


@pytest.mark.asyncio
async def test_mixed_completion_proposal_is_corrected_without_ending_task(rig, tmp_path):
    response = reply("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]})
    response.tool_calls.append(ToolCall("done", "finish_task", {"status": "completed", "summary": "Done"}))
    rig.provider.chat.side_effect = [response, reply("peek"), completed()]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 2
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", "peek"]


@pytest.mark.asyncio
async def test_text_only_response_can_continue(rig, tmp_path):
    rig.provider.chat.side_effect = [
        AssistantMessage("I will inspect again", [], FinishReason.STOP),
        reply("peek"), completed(),
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 2


@pytest.mark.asyncio
async def test_partial_batch_feedback_allows_remaining_work(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("sequence", {"actions": [{"tool_name": "tap", "arg": [0.1, 0.1, 0.2, 0.2]}]}),
        reply("go_back"), completed(),
    ]
    rig.mcp.call_tool.side_effect = [
        rig.frame,
        [{"type": "text", "text": "1 tap FAIL (target unavailable)"}, rig.frame[1]],
        rig.frame,
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 2
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", "sequence", "go_back"]


@pytest.mark.asyncio
async def test_error_in_multi_call_reply_returns_to_agent_before_remaining_actions(rig, tmp_path):
    response = reply("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]})
    response.tool_calls.append(ToolCall("second", "tap", {"bbox": [0.6, 0.6, 0.7, 0.7]}))
    rig.provider.chat.side_effect = [response, reply("peek"), completed()]
    rig.mcp.call_tool.side_effect = [rig.frame, runner.ToolExecutionError("target unavailable"), rig.frame]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 2
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", "tap", "peek"]
    results = [m for m in rig.provider.chat.call_args.args[0] if isinstance(m, ToolResultMessage)]
    assert any(m.tool_call_id == "second" for m in results)


@pytest.mark.asyncio
async def test_wake_is_one_continuous_batch_and_logs_physical_actions(rig, tmp_path):
    rig.provider.chat.side_effect = [reply("wake_screen"), completed()]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 1
    assert rig.mcp.call_tool.call_args_list[1].args == (
        "sequence",
        runner.wake_sequence_arguments(),
    )
    assert rig.mcp.call_tool.await_count == 2  # initial peek, one physical batch
    events = [
        json.loads(line)
        for line in (tmp_path / "events.jsonl").read_text().splitlines()
    ]
    start = next(row for row in events if row["event"] == "tool_start")
    assert start["tool"] == "wake_screen"
    assert start["execution_arguments"] == runner.wake_sequence_arguments()


@pytest.mark.asyncio
async def test_observe_only_does_not_offer_or_execute_wake(rig, tmp_path):
    rig.provider.chat.return_value = reply("wake_screen")
    report = await run(rig, tmp_path, observe_only=True)
    assert report.status == "limit" and report.steps == 20
    assert "wake_screen" not in {t["name"] for t in rig.provider.chat.call_args.args[1]}
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_wake_is_unavailable_without_batch_support(rig, tmp_path):
    rig.mcp.list_tools.return_value = [
        {"name": "peek", "input_schema": {"type": "object"}}
    ]
    rig.provider.chat.return_value = reply("wake_screen")
    report = await run(rig, tmp_path)
    assert report.status == "limit" and report.steps == 20
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_multiple_physical_calls_execute_in_order(rig, tmp_path):
    response = AssistantMessage(
        "",
        [
            ToolCall("wake", "wake_screen", {}),
            ToolCall("tap", "tap", {"bbox": [0.2, 0.2, 0.3, 0.3]}),
        ],
        FinishReason.TOOL_CALLS,
    )
    rig.provider.chat.side_effect = [response, completed()]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 2
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", "sequence", "tap"]


@pytest.mark.asyncio
async def test_partial_wake_failure_stops_without_replaying_batch(rig, tmp_path):
    rig.provider.chat.side_effect = [reply("wake_screen"), completed()]
    rig.mcp.call_tool.side_effect = [
        rig.frame,
        [{"type": "text", "text": "1 double_tap ok\n2 swipe FAIL (serial timeout)"}],
    ]
    report = await run(rig, tmp_path)
    assert report.status == "error" and "Hardware fault" in report.summary
    assert rig.mcp.call_tool.await_count == 2
    assert rig.provider.chat.await_count == 1


@pytest.mark.asyncio
async def test_app_references_are_read_only_and_keep_fresh_camera(
    rig, tmp_path, mocker
):
    app = {
        "id": "sample",
        "name": "Sample",
        "availability": "unverified",
        "verified_scope": [],
        "scenarios": [],
        "skill": {"status": "placeholder"},
    }
    mocker.patch.object(runner, "read_catalog", return_value={"apps": [app]})
    mocker.patch.object(runner, "find_app", return_value=app)
    mocker.patch.object(
        runner,
        "read_app_skill",
        return_value={
            "status": "placeholder",
            "body": "",
            "message": "Pending skill",
            "content": "Unfinished scaffold must not become procedure instructions",
        },
    )
    rig.provider.chat.side_effect = [
        reply("app_catalog"),
        reply("app_skill", {"app_id": "sample"}),
        completed(),
    ]
    report = await run(rig, tmp_path, observe_only=True)
    assert report.status == "completed" and report.steps == 2
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})
    assert rig.read.await_count == 2  # references do not query hardware
    events = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert "Unfinished scaffold" not in events
    assert '"skill_status"' in events.replace('\\"', '"')


@pytest.mark.asyncio
async def test_unknown_app_reference_does_not_operate_phone(rig, tmp_path, mocker):
    mocker.patch.object(runner, "find_app", return_value=None)
    rig.provider.chat.side_effect = [
        reply("app_skill", {"app_id": "unknown"}),
        completed(),
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed"
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})
    assert "unknown_app" in (tmp_path / "events.jsonl").read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_observe_only_hides_and_rejects_physical_actions(rig, tmp_path):
    rig.provider.chat.side_effect = [reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]}), completed()]
    report = await run(rig, tmp_path, observe_only=True)
    assert report.status == "completed" and report.steps == 1
    assert rig.mcp.call_tool.await_count == 1
    tools = rig.provider.chat.call_args.args[1]
    assert not {tool["name"] for tool in tools} & (
        runner.TOUCH_TOOLS | runner.NAV_TOOLS
    )


@pytest.mark.asyncio
async def test_step_limit_never_sends_next_action(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("peek"),
        reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]}),
    ]
    report = await run(rig, tmp_path, max_steps=1)
    assert report.status == "limit"
    assert [call.args[0] for call in rig.mcp.call_tool.call_args_list] == [
        "peek",
        "peek",
    ]


@pytest.mark.asyncio
async def test_uncertain_tool_failure_is_not_retried(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]}),
        completed(),
    ]
    rig.mcp.call_tool.side_effect = [rig.frame, RuntimeError("serial timeout")]
    report = await run(rig, tmp_path)
    assert report.status == "error"
    assert rig.mcp.call_tool.await_count == 2
    assert rig.provider.chat.await_count == 1


@pytest.mark.asyncio
async def test_operator_stop_after_model_reply_never_dispatches_its_action(
    rig, tmp_path
):
    from touchtrace.agent.task_control import TaskControl

    control = TaskControl()

    async def respond(*args, **kwargs):
        control.stop()
        return reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]})

    rig.provider.chat.side_effect = respond
    report = await run(rig, tmp_path, checkpoint=control.checkpoint)
    assert report.status == "stopped" and report.steps == 0
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_operator_stop_during_status_check_never_dispatches_next_action(
    rig, tmp_path
):
    from touchtrace.agent.task_control import TaskControl

    control = TaskControl()
    calls = 0

    async def status(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            control.stop()
        return rig.status

    rig.read.side_effect = status
    rig.provider.chat.return_value = reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]})
    report = await run(rig, tmp_path, checkpoint=control.checkpoint)
    assert report.status == "stopped" and report.steps == 0
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_missing_post_action_image_can_be_reobserved(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]}),
        completed(),
        reply("peek"),
        completed(),
    ]
    rig.mcp.call_tool.side_effect = [
        rig.frame,
        [{"type": "text", "text": "Tapped; camera failed"}],
        rig.frame,
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 3


@pytest.mark.asyncio
async def test_entire_reply_is_checked_before_any_action(rig, tmp_path):
    response = reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]})
    response.tool_calls.append(ToolCall("bad", "send_to_clipboard", {"text": "test"}))
    rig.provider.chat.return_value = response
    assert (await run(rig, tmp_path)).status == "limit"
    assert rig.mcp.call_tool.await_count == 1


@pytest.mark.asyncio
async def test_truncated_response_never_reaches_hardware(rig, tmp_path):
    rig.provider.chat.return_value = reply("tap", {}, finish=FinishReason.LENGTH)
    assert (await run(rig, tmp_path)).status == "error"
    assert rig.mcp.call_tool.await_count == 1


@pytest.mark.asyncio
async def test_unready_server_never_calls_provider_or_camera(rig, tmp_path):
    rig.read.side_effect = RuntimeError("not ready")
    assert (await run(rig, tmp_path)).status == "error"
    rig.factory.assert_not_called()
    rig.mcp.call_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_unverified_navigation_not_sent(rig, tmp_path):
    rig.status["phone_capabilities"]["verified"]["home_screen"] = False
    rig.provider.chat.return_value = reply("home_screen")
    assert (await run(rig, tmp_path)).status == "limit"
    assert rig.mcp.call_tool.await_count == 1


@pytest.mark.asyncio
async def test_cancellation_records_interruption_and_closes_client(rig, tmp_path):
    rig.provider.chat.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        await run(rig, tmp_path)
    assert json.loads((tmp_path / "result.json").read_text())["status"] == "cancelled"
    rig.provider.aclose.assert_awaited_once()


def test_retiring_images_preserves_tool_pairs_and_text():
    image = ImageBlock("image/png", "sample")
    history = [
        SystemMessage("system"),
        UserMessage([TextBlock("task"), image]),
        ToolResultMessage("old", [TextBlock("old result"), image]),
        ToolResultMessage("new", [TextBlock("new result"), image]),
    ]
    runner.keep_latest_image(history)
    assert history[1] == UserMessage([TextBlock("task")])
    assert history[2] == ToolResultMessage("old", [TextBlock("old result")])
    assert image in history[3].content


@pytest.mark.asyncio
async def test_two_coordinate_swipe_is_corrected_before_dispatch(rig, tmp_path):
    bad = reply("swipe", {"bbox": [0.5, 0.5], "direction": "left", "size": "xl"})
    good = reply(
        "swipe", {"bbox": [0.48, 0.48, 0.52, 0.52], "direction": "left", "size": "xl"}
    )
    rig.provider.chat.side_effect = [bad, good, completed()]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.steps == 2
    assert [call.args[0] for call in rig.mcp.call_tool.call_args_list] == [
        "peek",
        "swipe",
    ]
    assert rig.mcp.call_tool.call_args.args[1]["bbox"] == [0.78, 0.49, 0.8, 0.51]
    history = rig.provider.chat.call_args.args[0]
    rejected = [
        message
        for message in history
        if isinstance(message, ToolResultMessage) and message.is_error
    ]
    assert len(rejected) == 1 and "NOT EXECUTED" in rejected[0].content


@pytest.mark.asyncio
async def test_long_swipe_execution_logs_proposed_and_actual_coordinates(rig, tmp_path):
    args = {
        "bbox": [0.48, 0.48, 0.52, 0.52],
        "direction": "left",
        "size": "xl",
        "speed": "fast",
    }
    rig.provider.chat.side_effect = [
        reply("swipe", args), completed(), verification_reply()
    ]
    report = await run(rig, tmp_path, success_criteria=["Changed page is visible"])
    assert report.status == "completed"
    actual = rig.mcp.call_tool.call_args.args[1]
    assert actual["bbox"] == [0.78, 0.49, 0.8, 0.51]
    assert actual["speed"] == "slow"
    assert args["bbox"] == [0.48, 0.48, 0.52, 0.52]
    rows = [
        json.loads(line)
        for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    started = next(row for row in rows if row["event"] == "tool_start")
    assert started["arguments"] == actual and started["proposed_arguments"] == args
    assert report.memory["action_journal"][-1]["arguments"] == actual
    verification_text = next(
        block.text
        for block in rig.provider.chat.call_args.args[0][1].content
        if isinstance(block, TextBlock)
        and block.text.startswith("Executor-produced dispatch")
    )
    evidence = json.loads(verification_text.split("\n", 1)[1])
    assert evidence["actions"][-1]["arguments"] == actual
    assert evidence["actions"][-1]["arguments"] != args


@pytest.mark.asyncio
async def test_standard_swipe_mode_preserves_original_command(rig, tmp_path):
    args = {
        "bbox": [0.48, 0.48, 0.52, 0.52],
        "direction": "left",
        "size": "xl",
        "speed": "fast",
    }
    rig.provider.chat.side_effect = [reply("swipe", args), completed()]
    assert (await run(rig, tmp_path, long_swipes=False)).status == "completed"
    assert rig.mcp.call_tool.call_args.args[1] == args


@pytest.mark.asyncio
async def test_fixing_bad_swipe_does_not_replay_successful_tap(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply("tap", {"bbox": [0.45, 0.955, 0.55, 0.985]}),
        reply("swipe", {"bbox": [0.5, 0.5], "direction": "left"}),
        reply("swipe", {"bbox": [0.48, 0.48, 0.52, 0.52], "direction": "left"}),
        completed(),
    ]
    assert (await run(rig, tmp_path)).status == "completed"
    assert [call.args[0] for call in rig.mcp.call_tool.call_args_list] == [
        "peek",
        "tap",
        "swipe",
    ]


@pytest.mark.asyncio
async def test_nested_invalid_bbox_rejects_entire_sequence(rig, tmp_path):
    bad = reply(
        "sequence",
        {
            "actions": [
                {"tool_name": "tap", "arg": [0.2, 0.2, 0.3, 0.3]},
                {
                    "tool_name": "swipe",
                    "arg": {"bbox": [0.5, 0.5], "direction": "left"},
                },
            ]
        },
    )
    rig.provider.chat.side_effect = [
        bad,
        completed(),
    ]
    assert (await run(rig, tmp_path)).status == "completed"
    assert rig.mcp.call_tool.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("wrapped", [True, False])
@pytest.mark.parametrize("count", [1, 6, 32])
async def test_model_chosen_batch_length_is_not_split_or_repaired(
    rig, tmp_path, wrapped, count
):
    boxes = [
        [0.2, 0.2 + (i % 5) * 0.1, 0.4, 0.24 + (i % 5) * 0.1] for i in range(count)
    ]
    args = {
        "actions": [
            {"tool_name": "tap", "arg": {"bbox": bbox} if wrapped else bbox}
            for bbox in boxes
        ]
    }
    original = json.loads(json.dumps(args))
    rig.provider.chat.side_effect = [reply("sequence", args), completed()]

    report = await run(rig, tmp_path, max_steps=1)

    assert report.status == "completed" and report.steps == 1
    assert rig.provider.chat.await_count == 2  # batch + visible completion
    assert [call.args[0] for call in rig.mcp.call_tool.call_args_list] == [
        "peek",
        "sequence",
    ]
    native = {"actions": [{"tool_name": "tap", "arg": bbox} for bbox in boxes]}
    assert rig.mcp.call_tool.call_args.args[1] == native
    assert args == original
    rows = [
        json.loads(line)
        for line in (tmp_path / "events.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert not any(row["event"] == "arguments_rejected" for row in rows)
    started = next(row for row in rows if row["event"] == "tool_start")
    assert started["arguments"] == native
    assert started["proposed_arguments"] == original
    tools = rig.provider.chat.call_args.args[1]
    batch = next(tool for tool in tools if tool["name"] == "sequence")
    schema = batch["input_schema"]["properties"]["actions"]
    assert "maxItems" not in schema
    assert schema["items"]["anyOf"][0]["properties"]["arg"]["required"] == ["bbox"]


@pytest.mark.asyncio
async def test_old_server_batch_limit_reports_restart_before_task_actions(
    rig, tmp_path
):
    for tool in rig.mcp.list_tools.return_value:
        if tool["name"] == "sequence":
            tool["input_schema"] = {
                "type": "object",
                "properties": {
                    "actions": {"type": "array", "minItems": 2, "maxItems": 5}
                },
            }
    report = await run(rig, tmp_path)
    assert report.status == "error" and "Restart `touchtrace huawei`" in report.summary
    rig.mcp.call_tool.assert_not_awaited()
    rig.provider.chat.assert_not_awaited()


@pytest.mark.asyncio
async def test_batch_normalization_preserves_swipe_policy_and_press_types(
    rig, tmp_path
):
    rig.provider.chat.side_effect = [
        reply(
            "sequence",
            {
                "actions": [
                    {"tool_name": "double_tap", "arg": {"bbox": [0.2, 0.2, 0.3, 0.3]}},
                    {"tool_name": "long_press", "arg": {"bbox": [0.3, 0.3, 0.4, 0.4]}},
                    {
                        "tool_name": "swipe",
                        "arg": {
                            "bbox": [0.48, 0.48, 0.52, 0.52],
                            "direction": "left",
                            "size": "xl",
                            "speed": "fast",
                        },
                    },
                ]
            },
        ),
        completed(),
    ]
    assert (await run(rig, tmp_path)).status == "completed"
    actions = rig.mcp.call_tool.call_args.args[1]["actions"]
    assert actions[:2] == [
        {"tool_name": "double_tap", "arg": [0.2, 0.2, 0.3, 0.3]},
        {"tool_name": "long_press", "arg": [0.3, 0.3, 0.4, 0.4]},
    ]
    assert actions[2] == {
        "tool_name": "swipe",
        "arg": {
            "bbox": [0.78, 0.49, 0.8, 0.51],
            "direction": "left",
            "size": "xl",
            "speed": "slow",
        },
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "value",
    [
        {"bbox": [0.5, 0.5]},
        {"bbox": [-0.2, 0.2, 0.3, 0.3]},
        {"bbox": [0.3, 0.2, 0.2, 0.3]},
        {"bbox": [True, 0.2, 0.3, 0.3]},
        {"bbox": [0.2, 0.2, 0.3, 0.3], "repeat": 5},
    ],
)
async def test_batch_adapter_never_guesses_coordinates_or_drops_extra_fields(
    rig, tmp_path, value
):
    rig.provider.chat.side_effect = [
        reply(
            "sequence",
            {
                "actions": [
                    {"tool_name": "tap", "arg": [0.1, 0.1, 0.2, 0.2]},
                    {"tool_name": "tap", "arg": value},
                ]
            },
        ),
        completed(),
    ]
    assert (await run(rig, tmp_path)).status == "completed"
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_batch_cannot_bypass_unsupported_tool_filter(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply(
            "sequence",
            {
                "actions": [
                    {"tool_name": "tap", "arg": {"bbox": [0.1, 0.1, 0.2, 0.2]}},
                    {"tool_name": "send_to_clipboard", "arg": {"text": "test"}},
                ]
            },
        ),
        completed(),
    ]
    assert (await run(rig, tmp_path)).status == "completed"
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_wait_placeholder_is_repaired_without_replaying_earlier_batch(
    rig, tmp_path
):
    # Replay the proposals from task 20261029-143522-abad8b, without hardware.
    first = {
        "actions": [
            {"tool_name": "tap", "arg": {"bbox": [0.067, 0.896, 0.119, 0.923]}},
            {"tool_name": "tap", "arg": {"bbox": [0.27, 0.815, 0.37, 0.86]}},
        ]
    }
    keyboard = {"tool_name": "tap", "arg": {"bbox": [0.663, 0.877, 0.811, 0.939]}}
    bad = {"actions": [keyboard, {"tool_name": "wait_placeholder", "arg": {}}]}
    corrected = {"actions": [keyboard]}
    rig.provider.chat.side_effect = [
        reply("sequence", first),
        reply("sequence", bad),
        reply("sequence", corrected),
        completed(),
    ]

    report = await run(rig, tmp_path)

    assert report.status == "completed" and report.steps == 3
    assert [call.args[0] for call in rig.mcp.call_tool.call_args_list] == [
        "peek",
        "sequence",
        "sequence",
    ]
    assert rig.mcp.call_tool.call_args_list[1].args[1] == {
        "actions": [
            {"tool_name": "tap", "arg": [0.067, 0.896, 0.119, 0.923]},
            {"tool_name": "tap", "arg": [0.27, 0.815, 0.37, 0.86]},
        ]
    }
    assert rig.mcp.call_tool.call_args_list[2].args[1] == {
        "actions": [
            {"tool_name": "tap", "arg": [0.663, 0.877, 0.811, 0.939]},
        ]
    }
    history = rig.provider.chat.call_args.args[0]
    rejected = [
        message
        for message in history
        if isinstance(message, ToolResultMessage) and message.is_error
    ]
    assert len(rejected) == 1
    assert "sequence action 2" in rejected[0].content
    assert "wait_placeholder" in rejected[0].content
    assert "Nothing in this reply was executed" in rejected[0].content
    assert "earlier successful actions remain in effect" in rejected[0].content
    assert bad["actions"][1] == {"tool_name": "wait_placeholder", "arg": {}}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad_action",
    [
        "tap",
        {},
        {"tool_name": None, "arg": {}},
        {"tool_name": ["tap"], "arg": {}},
        {"tool_name": {"name": "tap"}, "arg": {}},
        {"tool_name": "tap"},
        {"tool_name": "tap", "arg": [0.2, 0.2, 0.3, 0.3], "repeat": 3},
        {"tool_name": "wait", "arg": {"seconds": 1}},
    ],
)
async def test_malformed_batch_actions_are_repairable_and_never_dispatched(
    rig, tmp_path, bad_action
):
    rig.provider.chat.side_effect = [
        reply(
            "sequence",
            {
                "actions": [
                    {"tool_name": "tap", "arg": [0.2, 0.2, 0.3, 0.3]},
                    bad_action,
                ]
            },
        ),
        completed(),
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed"
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})
    errors = [
        message
        for message in rig.provider.chat.call_args.args[0]
        if isinstance(message, ToolResultMessage) and message.is_error
    ]
    assert len(errors) == 1 and "sequence action 2" in errors[0].content


@pytest.mark.asyncio
async def test_invented_batch_actions_have_a_bounded_repair_budget(rig, tmp_path):
    rig.provider.chat.return_value = reply(
        "sequence",
        {
            "actions": [
                {"tool_name": "wait_placeholder", "arg": {}},
            ]
        },
    )
    report = await run(rig, tmp_path)
    assert report.status == "limit" and report.steps == 20
    assert rig.provider.chat.await_count == 20
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_partial_batch_failure_stops_task_and_never_replays(rig, tmp_path):
    rig.provider.chat.side_effect = [
        reply(
            "sequence",
            {
                "actions": [
                    {"tool_name": "tap", "arg": {"bbox": [0.1, 0.1, 0.2, 0.2]}},
                    {"tool_name": "tap", "arg": {"bbox": [0.3, 0.3, 0.4, 0.4]}},
                ]
            },
        ),
        completed(),
    ]
    rig.mcp.call_tool.side_effect = [
        rig.frame,
        [
            {"type": "text", "text": "1 tap ok — Tapped\n2 tap FAIL (arm jammed)"},
            *rig.frame[1:],
        ],
    ]
    report = await run(rig, tmp_path)
    assert report.status == "error" and "2 tap FAIL" in report.summary
    assert rig.provider.chat.await_count == 1
    assert rig.mcp.call_tool.await_count == 2


@pytest.mark.asyncio
async def test_batch_failure_marker_in_ocr_does_not_stop_successful_batch(
    rig, tmp_path
):
    rig.provider.chat.side_effect = [
        reply(
            "sequence",
            {
                "actions": [
                    {"tool_name": "tap", "arg": {"bbox": [0.1, 0.1, 0.2, 0.2]}},
                    {"tool_name": "tap", "arg": {"bbox": [0.3, 0.3, 0.4, 0.4]}},
                ]
            },
        ),
        completed(),
    ]
    rig.mcp.call_tool.side_effect = [
        rig.frame,
        [
            {"type": "text", "text": "1 tap ok — Tapped\n2 tap ok — Tapped"},
            *rig.frame[1:],
            {"type": "text", "text": "2 tap FAIL (text visible on phone)"},
        ],
    ]
    assert (await run(rig, tmp_path)).status == "completed"


@pytest.mark.asyncio
async def test_bad_arguments_have_a_bounded_repair_budget(rig, tmp_path):
    rig.provider.chat.return_value = reply(
        "swipe", {"bbox": [0.5, 0.5], "direction": "left"}
    )
    report = await run(rig, tmp_path)
    assert report.status == "limit" and report.steps == 20
    assert rig.provider.chat.await_count == 20
    assert rig.mcp.call_tool.await_count == 1


@pytest.mark.asyncio
async def test_invalid_call_in_reply_does_not_actuate_its_valid_peer(rig, tmp_path):
    response = reply("tap", {"bbox": [0.2, 0.2, 0.3, 0.3]})
    response.tool_calls.append(
        ToolCall("bad-swipe", "swipe", {"bbox": [0.5, 0.5], "direction": "left"})
    )
    rig.provider.chat.side_effect = [
        response,
        completed(),
    ]
    assert (await run(rig, tmp_path)).status == "completed"
    assert rig.mcp.call_tool.await_count == 1
    rejected = [
        message
        for message in rig.provider.chat.call_args.args[0]
        if isinstance(message, ToolResultMessage) and message.is_error
    ]
    assert len(rejected) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "observe_only,profile,calibrated,expected",
    [
        (False, "huawei", True, False),
        (True, "huawei", True, True),
        (True, "huawei", False, False),
        (True, "ios", True, False),
    ],
)
async def test_status_gate_keeps_observation_separate_from_execution(
    mocker, observe_only, profile, calibrated, expected
):
    original = httpx.AsyncClient
    payload = {
        "ready": False,
        "calibrated": calibrated,
        "origin_pinned": True,
        "phone_capabilities": {"profile": profile, "camera_observation": True},
    }
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    mocker.patch.object(
        runner.httpx,
        "AsyncClient",
        side_effect=lambda **kwargs: original(transport=transport, **kwargs),
    )
    if expected:
        assert (
            await runner.read_status("http://127.0.0.1:8048", observe_only=observe_only)
            == payload
        )
    else:
        with pytest.raises(RuntimeError):
            await runner.read_status("http://127.0.0.1:8048", observe_only=observe_only)


@pytest.mark.asyncio
async def test_progress_survives_later_hardware_failure_within_shared_budget(
    rig, tmp_path
):
    rig.provider.chat.side_effect = [
        progress(),
        reply("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]}),
    ]
    rig.mcp.call_tool.side_effect = [rig.frame, RuntimeError("disconnected")]
    observed = []
    report = await run(
        rig,
        tmp_path,
        max_steps=2,
        on_event=observed.append,
        run_context={
            "run_id": "run1",
            "item_id": "item1",
            "phase": "enter",
            "attempt": 1,
        },
    )
    assert report.status == "error"
    assert report.steps == 2 and report.metrics["progress_updates"] == 1
    assert report.memory["completed_steps"] == ["Opened first product"]
    assert report.memory["progress_source"] == "model_interpretation"
    assert report.memory["progress_evidence"]["reference"].endswith("initial-0.png")
    assert report.metrics["uncertain_gestures"] == 1
    assert report.metrics["acknowledged_gestures"] == 0
    assert any(
        e["event"] == "progress" and e["run_context"]["item_id"] == "item1"
        for e in observed
    )
    saved = json.loads((tmp_path / "memory.json").read_text(encoding="utf-8"))
    assert saved["completed_steps"] == report.memory["completed_steps"]
    assert not saved["action_journal"][-1]["has_post_action_observation"]


@pytest.mark.asyncio
async def test_restore_memory_is_historical_and_new_phase_uses_new_frame(rig, tmp_path):
    old = {
        "completed_steps": ["Selected an audiobook"],
        "current_state": "Playing",
        "last_observation": {"reference": "old.png", "time": 1},
    }
    rig.provider.chat.side_effect = [completed()]
    report = await run(
        rig,
        tmp_path,
        memory=old,
        shared_state={"prior_item": "audio"},
        run_context={"phase": "hold_check"},
    )
    assert report.status == "completed"
    assert report.memory["completed_steps"] == old["completed_steps"]
    assert report.memory["restored_state_needs_revalidation"] is True
    assert report.memory["last_observation"]["reference"] != "old.png"
    assert old["last_observation"]["reference"] == "old.png"  # caller state not mutated
    assert report.verification["status"] == "claimed"


@pytest.mark.asyncio
@pytest.mark.parametrize("compact", [False, True])
async def test_hold_progress_update_cannot_replace_previous_check_baseline(
    rig, tmp_path, compact
):
    prior = {
        "current_state": "Same episode playing at 01:20",
        "facts": ["Previous check: 01:20"],
        "last_observation": {"reference": "previous-check.jpg", "time": 1},
    }
    responses = iter(
        [
            reply("peek"),
            reply(
                "update_progress",
                {
                    "completed_steps": ["Observed 01:43 then 01:53"],
                    "remaining_steps": [],
                    "current_state": "Same episode playing at 01:53",
                    "facts": ["This check: 01:43 -> 01:53"],
                },
            ),
            *[reply("peek") for _ in range(5)],
            completed(),
        ]
    )
    seen_updated_memory = False

    async def respond(history, tools, **kwargs):
        nonlocal seen_updated_memory
        if tools[0]["name"] == "report_verification":
            return verification_reply()
        baseline = next(
            block.text
            for block in history[1].content
            if isinstance(block, TextBlock) and block.text.startswith("PHASE START BASELINE")
        )
        frozen = json.loads(baseline.partition("\n")[2])
        assert frozen == prior
        working_text = history[2].content
        assert "current working state" in working_text
        working = json.loads(
            working_text.partition("\n")[2].split("\nEarlier context excerpt")[0]
        )
        if working["current_state"].endswith("01:53"):
            seen_updated_memory = True
            assert frozen["current_state"].endswith("01:20")
            assert "01:53" not in baseline
        return next(responses)

    rig.provider.chat.side_effect = respond
    report = await run(
        rig,
        tmp_path,
        memory=prior,
        run_context={"phase": "hold_check"},
        observe_only=True,
        max_steps=12,
        success_criteria=["Same episode has advanced since the previous check"],
        context_token_budget=2000 if compact else 100000,
    )
    assert report.status == "completed", report.summary
    assert seen_updated_memory
    assert bool(report.metrics["context_compactions"]) is compact
    assert report.memory["current_state"].endswith("01:53")
    assert prior["current_state"].endswith("01:20")
    assert {call.args[0] for call in rig.mcp.call_tool.call_args_list} == {"peek"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "verdict, expected",
    [("passed", "completed"), ("failed", "limit"), ("unknown", "limit")],
)
async def test_acceptance_criteria_use_separate_read_only_review(
    rig, tmp_path, verdict, expected
):
    rig.provider.chat.side_effect = [
        reply("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]}),
        progress(),
        completed(),
        verification_reply(verdict),
    ]
    report = await run(rig, tmp_path, max_steps=2, success_criteria=["Settings screen is visible"])
    assert report.status == expected
    assert report.verification["status"] == (
        "verified" if verdict == "passed" else verdict
    )
    assert report.metrics["verification_calls"] == 1
    verify_history, verify_tools = rig.provider.chat.call_args.args
    assert {t["name"] for t in verify_tools} == {"report_verification"}
    text = "\n".join(
        b.text for b in verify_history[1].content if isinstance(b, TextBlock)
    )
    assert "Requested screen is visible" not in text  # no executor completion claim
    assert "First detail page is visible" not in text  # no model memory assertions
    assert "acknowledged_gestures" in text
    assert len([b for b in verify_history[1].content if isinstance(b, ImageBlock)]) == 2
    assert rig.mcp.call_tool.await_count == 2  # verifier cannot touch the phone


@pytest.mark.asyncio
async def test_short_identity_trace_keeps_launcher_before_pinned_app_frames(
    rig, tmp_path
):
    rig.provider.chat.side_effect = [
        reply("swipe", {"bbox": [0.7, 0.5, 0.8, 0.6], "direction": "left"}),
        reply("swipe", {"bbox": [0.7, 0.5, 0.8, 0.6], "direction": "left"}),
        reply("tap", {"bbox": [0.78, 0.33, 0.94, 0.41]}),
        progress(),  # First progress update occurs after opening the app.
        reply("tap", {"bbox": [0.1, 0.6, 0.4, 0.7]}),
        reply("peek"),
        progress(),
        completed(),
        verification_reply(),
    ]
    report = await run(rig, tmp_path, success_criteria=["App identity is confirmed"])
    assert report.status == "completed"
    references = report.verification["evidence_frames"]
    assert len(references) == 6
    assert any(reference.endswith("002-swipe-0.png") for reference in references)
    action = report.memory["action_journal"][2]
    assert action["arguments"]["bbox"] == [0.78, 0.33, 0.94, 0.41]
    assert action["before_observation"]["reference"] in references
    assert action["evidence"]["reference"] in references
    verification_system = rig.provider.chat.call_args.args[0][0].content
    assert "app name need not remain visible on the final screen" in verification_system
    assert "If this evidence chain is absent, identity remains unknown" in verification_system


@pytest.mark.asyncio
async def test_long_verification_trace_pairs_entry_checkpoint_with_dispatch_frame(rig):
    frames = [
        {
            "reference": f"frame-{index}",
            "time": index,
            "image": ImageBlock("image/png", "sample"),
            "checkpoint": index in (3, 5, 7, 9, 11),
        }
        for index in range(12)
    ]
    actions = [
        {
            "has_post_action_observation": True,
            "before_observation": {"reference": f"frame-{index - 1}"},
            "evidence": {"reference": f"frame-{index}"},
        }
        for index in (3, 5, 7, 9, 11)
    ]
    rig.provider.chat.return_value = verification_reply()
    result = await runner.verify_outcome(
        rig.provider,
        ["App identity and latest state"],
        frames,
        lambda *args, **kwargs: None,
        {"actions": actions},
    )
    references = result["evidence_frames"]
    assert len(references) <= 8
    assert {"frame-2", "frame-3", "frame-10", "frame-11"} <= set(references)
    indices = [int(reference.split("-")[1]) for reference in references]
    assert indices == sorted(indices)
    rig.mcp.call_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_saved_evidence_criteria_do_not_request_in_app_favorite(rig, tmp_path):
    rig.provider.chat.side_effect = [completed(), verification_reply("unknown")]
    report = await run(rig, tmp_path, max_steps=1, success_criteria=["热搜榜和所选话题名称已保存"])
    verification_system = rig.provider.chat.call_args.args[0][0].content
    assert "supplied local camera frames and program action logs" in verification_system
    assert "not an in-app save, favorite or download action" in verification_system
    assert "Only require such an in-app action when explicitly requested" in verification_system
    assert "recorded fact must still be visible" in verification_system
    # Clarifying where evidence is recorded does not relax an unknown verdict.
    assert report.status == "limit"
    rig.mcp.call_tool.assert_awaited_once_with("peek", {})


@pytest.mark.asyncio
async def test_malformed_verification_cannot_report_success(rig, tmp_path):
    rig.provider.chat.side_effect = [
        completed(),
        reply("report_verification", {"checks": []}),
    ]
    report = await run(rig, tmp_path, max_steps=1, success_criteria=["Settings visible"])
    assert report.status == "limit" and report.verification["status"] == "unknown"
    assert "error" in report.verification


@pytest.mark.asyncio
async def test_batch_counts_native_gestures_and_partial_acknowledgements(rig, tmp_path):
    actions = [
        {"tool_name": "tap", "arg": [0.1, 0.1, 0.2, 0.2]},
        {"tool_name": "double_tap", "arg": [0.2, 0.2, 0.3, 0.3]},
        {
            "tool_name": "swipe",
            "arg": {"bbox": [0.4, 0.4, 0.5, 0.5], "direction": "up"},
        },
    ]
    rig.provider.chat.side_effect = [reply("sequence", {"actions": actions})]
    rig.mcp.call_tool.side_effect = [
        rig.frame,
        [{"type": "text", "text": "1 tap ok\n2 double_tap FAIL (timeout)"}],
    ]
    report = await run(rig, tmp_path)
    assert report.status == "error"
    assert report.metrics["attempted_gestures"] == 3
    assert report.metrics["attempted_contacts"] == 4
    assert report.metrics["acknowledged_gestures"] == 1
    assert report.metrics["uncertain_gestures"] == 2


@pytest.mark.asyncio
async def test_repeated_no_change_press_remains_agents_choice(rig, tmp_path):
    tap = reply("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]})
    rig.provider.chat.side_effect = [
        tap,
        tap,
        tap,
        tap,
        completed(),
    ]
    no_change = [
        {"type": "text", "text": "tap ok | screen: no visible change"},
        rig.frame[1],
    ]
    rig.mcp.call_tool.side_effect = [rig.frame, no_change, no_change, no_change, no_change]
    report = await run(rig, tmp_path)
    assert report.status == "completed"
    assert rig.mcp.call_tool.await_count == 5  # initial + 4 presses
    assert report.metrics["attempted_gestures"] == 4
    assert "loop_rejected" not in (tmp_path / "events.jsonl").read_text()


@pytest.mark.asyncio
async def test_legitimate_repeated_swipes_are_not_blocked_by_no_change_guard(
    rig, tmp_path
):
    swipe = reply("swipe", {"bbox": [0.4, 0.4, 0.5, 0.5], "direction": "up"})
    rig.provider.chat.side_effect = [swipe, swipe, swipe, swipe, completed()]
    rig.mcp.call_tool.return_value = [
        {"type": "text", "text": "swipe ok | screen: no visible change"},
        rig.frame[1],
    ]
    report = await run(rig, tmp_path)
    assert report.status == "completed" and report.metrics["attempted_gestures"] == 4


@pytest.mark.asyncio
async def test_frozen_skill_used_despite_source_file_changes(rig, tmp_path, mocker):
    mocker.patch.object(
        runner, "find_app", return_value={"id": "sample", "name": "Sample"}
    )
    mocker.patch.object(
        runner,
        "read_app_skill",
        return_value={
            "status": "ready",
            "body": "CHANGED LIVE BODY",
            "message": "live",
        },
    )
    rig.provider.chat.side_effect = [
        reply("app_skill", {"app_id": "sample"}),
        completed(),
    ]
    report = await run(
        rig,
        tmp_path,
        skill_snapshots={
            "sample": {
                "status": "ready",
                "body": "FROZEN ORIGINAL BODY",
                "sha256": "abc",
            }
        },
    )
    assert report.status == "completed"
    events = (tmp_path / "events.jsonl").read_text(encoding="utf-8")
    assert "FROZEN ORIGINAL BODY" in events and "CHANGED LIVE BODY" not in events


@pytest.mark.asyncio
@pytest.mark.parametrize("batch", [False, True])
async def test_inertial_swipe_reaches_mcp_without_bbox_or_speed_rewrite(rig, tmp_path, batch):
    actions = [{"tool_name": "inertial_swipe", "arg": {}} for _ in range(3)]
    name, args = ("sequence", {"actions": actions}) if batch else ("inertial_swipe", {})
    rig.provider.chat.side_effect = [reply(name, args), completed()]
    report = await run(rig, tmp_path, max_steps=1)
    assert report.status == "completed"
    assert rig.mcp.call_tool.call_args.args == (name, args)
    assert [c.args[0] for c in rig.mcp.call_tool.call_args_list] == ["peek", name]
