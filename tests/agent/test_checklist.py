"""Checklist budgets, operator controls, persistence and shared-rig exclusion."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from touchtrace.agent.huawei_task import TaskReport
from touchtrace.port.locks import FileLockBusy, exclusive_file_lock
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import BoardBusy, ChecklistRunner


def plan(count=3, **options):
    return Checklist.model_validate(
        {
            "items": [
                {
                    "id": f"item-{i}",
                    "title": f"Task {i}",
                    "task": f"Do task {i}",
                    "max_steps": 20,
                }
                for i in range(count)
            ],
            **options,
        }
    )


def make_board(tmp_path, runner=None, status=None):
    async def complete(task, model, base, **kwargs):
        await kwargs["checkpoint"]()
        kwargs["on_event"](
            {
                "event": "tool_start",
                "step": kwargs["max_steps"],
                "tool": "tap",
                "arguments": {"bbox": [0.1, 0.1, 0.2, 0.2]},
            }
        )
        return TaskReport(
            "completed", "Visible result", kwargs["max_steps"], kwargs["directory"]
        )

    board = ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        base_url="http://127.0.0.1:9048",
        model="openai/test-model",
        task_runner=runner or AsyncMock(side_effect=complete),
        status_reader=status or AsyncMock(return_value={"ready": True}),
    )
    board.lock_path = tmp_path / "shared.lock"
    return board


async def finish(board):
    assert board.worker is not None
    await asyncio.wait_for(board.worker, 2)


async def test_many_items_have_independent_twenty_call_budgets(tmp_path):
    board = make_board(tmp_path)
    board.update(plan(25))
    await board.start()
    await finish(board)
    assert board.status == "completed"
    assert len(board.results) == 25
    assert sum(item["steps"] for item in board.results.values()) == 500
    assert board.task_runner.await_count == 25
    assert all(
        call.kwargs["max_steps"] == 20 for call in board.task_runner.call_args_list
    )
    assert (
        len({call.kwargs["directory"] for call in board.task_runner.call_args_list})
        == 25
    )
    assert "Do task 1" not in board.task_runner.call_args_list[0].args[0]
    assert "Visible result" in board.task_runner.call_args_list[1].args[0]


async def test_failure_keeps_following_items_pending_then_explicit_retry(tmp_path):
    outcomes = iter(["completed", "limit", "completed", "completed"])

    async def run(task, model, base, **kwargs):
        return TaskReport(
            next(outcomes), "Last screen observed", 20, kwargs["directory"]
        )

    runner = AsyncMock(side_effect=run)
    board = make_board(tmp_path, runner)
    board.update(plan())
    await board.start()
    await finish(board)
    assert board.status == "attention"
    assert [r["status"] for r in board.results.values()] == [
        "completed",
        "limit",
        "pending",
    ]
    with pytest.raises(ValueError, match="重试"):
        await board.start()
    board.change_item("item-1", "retry")
    await board.start()
    await finish(board)
    assert board.status == "completed"
    assert [r["attempts"] for r in board.results.values()] == [1, 2, 1]
    assert runner.await_count == 4
    assert "Do task 1" in runner.call_args_list[2].args[0]
    with pytest.raises(ValueError, match="已完成"):
        board.change_item("item-0", "retry")


async def test_skip_failure_and_disabled_items_without_issuing_them(tmp_path):
    board = make_board(tmp_path)
    p = plan()
    p.items[1].enabled = False
    board.update(p)
    board.change_item("item-0", "skip")
    await board.start()
    await finish(board)
    assert board.task_runner.await_count == 1
    assert "Do task 2" in board.task_runner.call_args.args[0]


async def test_continue_on_failure_is_an_explicit_plan_setting(tmp_path):
    calls = []

    async def run(task, model, base, **kwargs):
        calls.append(task)
        return TaskReport(
            "blocked" if len(calls) == 1 else "completed",
            "result",
            2,
            kwargs["directory"],
        )

    board = make_board(tmp_path, run)
    board.update(plan(2, stop_on_failure=False))
    await board.start()
    await finish(board)
    assert len(calls) == 2 and board.status == "finished"


async def test_pause_waits_for_safe_boundary_and_resumes_without_replay(tmp_path):
    entered, release, resumed = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def run(task, model, base, **kwargs):
        entered.set()
        await release.wait()
        await kwargs["checkpoint"]()
        resumed.set()
        return TaskReport("completed", "done", 1, kwargs["directory"])

    board = make_board(tmp_path, run)
    board.update(plan(1))
    await board.start()
    await entered.wait()
    board.pause()
    assert board.status == "pausing"
    release.set()
    for _ in range(10):
        if board.status == "paused":
            break
        await asyncio.sleep(0)
    assert board.status == "paused" and not resumed.is_set()
    with pytest.raises(BoardBusy):
        board.update(plan(2))
    with pytest.raises(FileLockBusy):
        with exclusive_file_lock(board.lock_path):
            pass
    board.resume()
    await finish(board)
    assert resumed.is_set() and board.results["item-0"]["attempts"] == 1


async def test_stop_after_inflight_work_never_advances_to_next_item(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()
    calls = []

    async def run(task, model, base, **kwargs):
        calls.append(task)
        entered.set()
        await release.wait()
        await kwargs["checkpoint"]()
        return TaskReport("completed", "done", 1, kwargs["directory"])

    board = make_board(tmp_path, run)
    board.update(plan(2))
    await board.start()
    await entered.wait()
    board.stop()
    assert board.status == "stopping"
    release.set()
    await finish(board)
    assert board.status == "stopped" and len(calls) == 1
    assert board.results["item-0"]["status"] == "stopped"
    assert board.results["item-1"]["status"] == "pending"
    with exclusive_file_lock(board.lock_path):
        pass


async def test_stop_during_readiness_check_prevents_first_item(tmp_path):
    entered, release = asyncio.Event(), asyncio.Event()

    async def status(*args, **kwargs):
        entered.set()
        await release.wait()
        return {"ready": True}

    board = make_board(tmp_path, status=status)
    board.update(plan(1))
    start = asyncio.create_task(board.start())
    await entered.wait()
    board.stop()
    release.set()
    await start
    assert board.status == "stopped"
    board.task_runner.assert_not_called()


async def test_readiness_failure_never_calls_model_or_marks_items_running(tmp_path):
    board = make_board(
        tmp_path, status=AsyncMock(side_effect=RuntimeError("not ready"))
    )
    board.update(plan(1))
    with pytest.raises(RuntimeError, match="not ready"):
        await board.start()
    board.task_runner.assert_not_called()
    assert board.results["item-0"]["status"] == "pending"


async def test_terminal_task_and_checklist_cannot_run_at_the_same_time(tmp_path):
    board = make_board(tmp_path)
    board.update(plan(1))
    with exclusive_file_lock(board.lock_path):
        with pytest.raises(FileLockBusy):
            await board.start()
    board.task_runner.assert_not_called()


async def test_restart_preserves_results_without_automatic_phone_calls(tmp_path):
    board = make_board(tmp_path)
    board.update(plan(2))
    board.status = "running"
    board.current = "item-0"
    board.results["item-0"].update(status="running", steps=8, attempts=1)
    board._save()
    restored = make_board(tmp_path)
    assert restored.status == "interrupted" and restored.results["item-0"]["steps"] == 8
    assert restored.results["item-0"]["status"] == "interrupted"
    assert restored.results["item-1"]["status"] == "pending"
    restored.task_runner.assert_not_called()


async def test_unchanged_completed_items_are_not_reset_by_editing_other_items(tmp_path):
    board = make_board(tmp_path)
    board.update(plan(1))
    await board.start()
    await finish(board)
    changed = plan(2)
    board.update(changed)
    assert board.results["item-0"]["status"] == "completed"
    await board.start()
    await finish(board)
    assert board.task_runner.await_count == 2


def test_unreadable_state_is_preserved_instead_of_overwritten(tmp_path):
    path = tmp_path / "state" / "checklist.json"
    path.parent.mkdir()
    path.write_text("not json")
    with pytest.raises(ValueError, match="无法读取"):
        make_board(tmp_path)
    assert path.read_text() == "not json"


def test_frame_path_cannot_escape_log_directory(tmp_path):
    board = make_board(tmp_path)
    board.update(plan(1))
    outside = tmp_path / "secret.jpg"
    outside.write_bytes(b"secret")
    board.results["item-0"]["directory"] = str(tmp_path)
    with pytest.raises(ValueError):
        board.frame_path("item-0", "secret.jpg")
    with pytest.raises(ValueError):
        board.frame_path("item-0", "../secret.jpg")


async def test_live_log_retains_model_tool_and_terminal_output(tmp_path):
    full_result = "tool output " * 250 + "id [kind] final detail"
    async def run(task, model, base, **kwargs):
        emit = kwargs["on_event"]
        emit({"event": "model_wait", "turn": 1})
        emit({"event": "model", "content": "Opening the selected app"})
        emit({"event": "tool_start", "step": 1, "tool": "tap", "arguments": {"bbox": [.1, .1, .2, .2]}})
        emit({"event": "tool_end", "step": 1, "tool": "tap", "text": full_result})
        emit({"event": "end", "status": "blocked", "summary": "Target page unavailable"})
        return TaskReport("blocked", "Target page unavailable", 1, kwargs["directory"])
    board = make_board(tmp_path, run)
    board.update(plan(1))
    await board.start()
    await finish(board)
    events = board.snapshot()["events"]
    assert any(e["kind"] == "waiting" for e in events)
    assert any(e["kind"] == "model" and e["text"] == "Opening the selected app" for e in events)
    action = next(e for e in events if e["kind"] == "action")
    assert "[1/20] tap" in action["text"]
    assert action["item_id"] == "item-0"
    assert next(e for e in events if e["kind"] == "result")["text"] == full_result
    assert any(e["kind"] == "task_result" and e["outcome"] == "blocked" for e in events)
    await board.close()
