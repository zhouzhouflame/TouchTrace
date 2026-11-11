"""Long-session limits use cooperative checkpoints, never replay physical work."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from touchtrace.agent.task_control import StopRequested
from touchtrace.agent.task_memory import ItemMemory
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import BoardBusy, ChecklistRunner
from touchtrace.taskboard.server import build_app


def report(kwargs, status="completed", memory=None):
    return SimpleNamespace(
        status=status,
        summary="Observed player",
        steps=1,
        memory=memory or {},
        verification={"status": "unknown"},
        metrics={},
        directory=kwargs["directory"],
    )


def board_for(tmp_path, run, clock, **options):
    async def ready(*args, **kwargs):
        return {"ready": True}

    async def sleep(seconds):
        clock[0] += seconds
        await asyncio.sleep(0)

    board = ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        model="openai/test",
        base_url="http://127.0.0.1:9048",
        task_runner=run,
        status_reader=ready,
        monotonic=lambda: clock[0],
        sleep=sleep,
        **options,
    )
    board.lock_path = tmp_path / "phone.lock"
    return board


async def finish(board):
    await asyncio.wait_for(board.worker, 2)


async def test_whole_run_limit_preserves_pending_and_can_continue(tmp_path):
    clock, calls = [0.0], []

    async def run(task, model, base, **kwargs):
        await kwargs["checkpoint"]()
        calls.append(kwargs["run_context"]["item_id"])
        clock[0] += 3  # An issued operation may finish after the deadline.
        return report(kwargs)

    board = board_for(tmp_path, run, clock)
    board.update(
        Checklist.model_validate(
            {
                "max_run_seconds": 5,
                "items": [{"id": str(i), "task": "Browse"} for i in range(3)],
            }
        )
    )
    await board.start()
    await finish(board)
    assert calls == ["0", "1"]
    assert board.results["2"]["status"] == "pending"
    assert board.status == "stopped"
    assert board.timing["stop_reason"] == "overall_time_limit"
    assert board.timing["elapsed_seconds"] == 6
    assert board._deadline_worker is None
    await board.start()  # A new explicit start gives remaining items a new window.
    await finish(board)
    assert calls == ["0", "1", "2"]
    assert board.status == "completed"
    assert len(board.timing_history) == 2


async def test_deadline_wakes_paused_checkpoint_without_new_actions(tmp_path):
    clock, issued = [0.0], []
    waiting, timer = asyncio.Event(), asyncio.Event()

    async def timer_sleep(seconds):
        await timer.wait()

    async def run(task, model, base, **kwargs):
        board.pause()
        waiting.set()
        await kwargs["checkpoint"]()
        issued.append("must not happen")
        return report(kwargs)

    board = board_for(tmp_path, run, clock, timer_sleep=timer_sleep)
    board.update(
        Checklist.model_validate(
            {
                "max_run_seconds": 5,
                "items": [{"id": "one", "task": "Browse"}],
            }
        )
    )
    await board.start()
    await waiting.wait()
    await asyncio.sleep(0)
    assert board.status == "paused"
    with pytest.raises(BoardBusy):
        board.new_round()
    clock[0] = 6
    timer.set()
    await finish(board)
    assert not issued
    assert board.status == "stopped"
    assert "时间上限" in board.message
    assert board.timing["stop_reason"] == "overall_time_limit"
    assert board.results["one"]["attempt_elapsed_seconds"] == 0


async def test_item_limit_during_hold_continues_without_reentering(tmp_path):
    clock, calls = [0.0], []

    async def run(task, model, base, **kwargs):
        calls.append((kwargs["run_context"]["item_id"], kwargs["run_context"]["phase"]))
        return report(kwargs)

    board = board_for(tmp_path, run, clock)
    board.update(
        Checklist.model_validate(
            {
                "stop_on_failure": False,
                "items": [
                    {
                        "id": "one",
                        "task": "Play",
                        "hold_seconds": 10,
                        "max_runtime_seconds": 3,
                        "exit_task": "Return",
                    },
                    {"id": "two", "task": "Browse"},
                ],
            }
        )
    )
    await board.start()
    await finish(board)
    assert calls == [("one", "enter"), ("two", "enter")]
    assert board.results["one"]["status"] == "limit"
    assert board.results["one"]["stop_reason"] == "item_time_limit"
    assert board.results["one"]["enter_completed"]
    assert not board.results["one"]["hold_completed"]
    assert board.results["two"]["status"] == "completed"
    assert not board.control.stopped


async def test_item_limit_caught_by_engine_still_becomes_budget_limit(tmp_path):
    clock = [0.0]

    async def run(task, model, base, **kwargs):
        clock[0] += 4
        try:
            await kwargs["checkpoint"]()
        except StopRequested as error:
            outcome = report(
                kwargs, "stopped", {"facts": ["Player opened before timeout"]}
            )
            outcome.summary = str(error)
            return outcome
        pytest.fail("time budget did not stop dispatch")

    board = board_for(tmp_path, run, clock)
    board.update(
        Checklist.model_validate(
            {
                "items": [{"id": "one", "task": "Play", "max_runtime_seconds": 3}],
            }
        )
    )
    await board.start()
    await finish(board)
    assert board.results["one"]["status"] == "limit"
    assert board.shared_state["one"]["result_status"] == "limit"
    assert board.shared_state["one"]["progress"]["facts"]


async def test_partial_progress_is_shared_as_unverified_history_only(tmp_path):
    clock, shared = [0.0], []

    async def run(task, model, base, **kwargs):
        shared.append(kwargs["shared_state"])
        return report(
            kwargs,
            "blocked" if len(shared) == 1 else "completed",
            {
                "facts": ["Selected visible hot term"],
                "completed_steps": ["Opened player"],
                "current_state": "Player visible",
                "action_journal": ["large receipt"],
            },
        )

    board = board_for(tmp_path, run, clock)
    board.update(
        Checklist.model_validate(
            {
                "stop_on_failure": False,
                "items": [
                    {"id": "one", "task": "Play", "app_id": "bilibili"},
                    {"id": "two", "task": "Next video", "app_id": "bilibili"},
                    {"id": "three", "task": "Browse posts", "app_id": "xiaohongshu"},
                ],
            }
        )
    )
    await board.start()
    await finish(board)
    assert shared[1]["one"]["result_status"] == "blocked"
    assert shared[1]["one"]["verification"]["status"] == "unknown"
    assert shared[1]["one"]["progress"]["completed_steps"] == ["Opened player"]
    assert "action_journal" not in shared[1]["one"]["progress"]
    assert not shared[2]


async def test_new_round_retains_archive_and_never_starts_phone(tmp_path):
    clock, calls = [0.0], []

    async def run(task, model, base, **kwargs):
        calls.append(task)
        return report(kwargs)

    board = board_for(tmp_path, run, clock)
    plan = Checklist.model_validate(
        {
            "max_run_seconds": 3600,
            "items": [
                {"id": "one", "task": "Browse", "max_runtime_seconds": 300},
            ],
        }
    )
    board.update(plan)
    await board.start()
    await finish(board)
    archive = board.logs / board.run_id / "checklist.json"
    old = archive.read_bytes()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(board)),
        base_url="http://127.0.0.1:8059",
    ) as client:
        response = await client.post("/api/control", json={"action": "new_round"})
        assert response.status_code == 200
        page = (await client.get("/")).text
    assert all(
        text in page for text in ("runMinutes", "newRoundBtn", "max_runtime_seconds")
    )
    assert board.results["one"]["status"] == "pending"
    assert board.run_id is None and not board.shared_state and not board.timing
    assert board.plan == plan
    assert len(calls) == 1 and archive.read_bytes() == old
    assert json.loads(board.path.read_text("utf-8"))["plan"]["max_run_seconds"] == 3600


async def test_restart_preserves_limits_but_never_resumes_automatically(tmp_path):
    clock, calls = [0.0], []

    async def run(*args, **kwargs):
        calls.append(1)
        return report(kwargs)

    board = board_for(tmp_path, run, clock)
    board.update(
        Checklist.model_validate(
            {
                "max_run_seconds": 3600,
                "items": [
                    {"id": "one", "task": "Browse", "max_runtime_seconds": 300},
                ],
            }
        )
    )
    board.status = "paused"
    board.timing = {"started_at": 123, "elapsed_seconds": 30, "limit_seconds": 3600}
    board._save()
    restored = board_for(tmp_path, run, clock)
    assert restored.status == "interrupted" and not restored.worker and not calls
    assert restored.timing["stop_reason"] == "service_interrupted"
    assert restored.plan.items[0].max_runtime_seconds == 300


def test_tied_timestamps_do_not_make_old_frame_a_post_action_observation(monkeypatch):
    monkeypatch.setattr("touchtrace.agent.task_memory.time.time", lambda: 100.0)
    memory = ItemMemory.create(None, None)
    memory.observe("initial.jpg", 100.0)
    row = memory.action("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]}, step=1)
    memory.action_result(row, None, "disconnected")
    assert not row["has_post_action_observation"]
    row = memory.action("tap", {"bbox": [0.1, 0.1, 0.2, 0.2]}, step=2)
    memory.observe("after-tap.jpg", 100.0)
    memory.action_result(row, "OK")
    assert row["has_post_action_observation"]


async def test_pause_is_excluded_from_item_budget(tmp_path):
    clock = [0.0]

    async def run(task, model, base, **kwargs):
        board.pause()
        clock[0] += 100
        board.resume()
        clock[0] += 1
        await kwargs["checkpoint"]()
        return report(kwargs)

    board = board_for(tmp_path, run, clock)
    board.update(
        Checklist.model_validate(
            {
                "items": [
                    {"id": "one", "task": "Browse", "max_runtime_seconds": 3},
                ]
            }
        )
    )
    await board.start()
    await finish(board)
    assert board.status == "completed"
    assert board.results["one"]["attempt_elapsed_seconds"] == 1
    assert board.timing["elapsed_seconds"] == 101


def test_natural_use_preset_has_fresh_session_and_current_view_criteria():
    path = (
        Path(__file__).resolve().parents[2] / "docs/examples/huawei-natural-use-1h.json"
    )
    plan = Checklist.model_validate_json(path.read_text("utf-8"))
    assert len(plan.items) == 72 and plan.max_run_seconds == 3600
    assert not plan.experiment_id and not plan.stop_on_failure
    assert all(item.max_runtime_seconds == 300 for item in plan.items)
    videos = [item for item in plan.items if item.app_id == "bilibili"]
    assert len(videos) == 24
    assert all(item.hold_seconds in (30, 40) for item in videos)
    assert all("当前画面" in item.success_criteria[0] for item in videos)
    assert all("热搜" not in item.success_criteria[0] for item in videos)
