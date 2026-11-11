"""Phase scheduling, recovery evidence and classifier export boundaries."""

import asyncio
import json
import zipfile
from types import SimpleNamespace

import pytest

from touchtrace.taskboard.experiment import execution_order, manifest
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import ChecklistRunner


class Clock:
    def __init__(self):
        self.now = 0.0

    async def sleep(self, seconds):
        self.now += seconds
        await asyncio.sleep(0)


def make_board(tmp_path, task_runner, clock=None):
    clock = clock or Clock()

    async def ready(*args, **kwargs):
        return {"ready": True}

    board = ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        base_url="http://127.0.0.1:9048",
        model="openai/test",
        task_runner=task_runner,
        status_reader=ready,
        monotonic=lambda: clock.now,
        sleep=clock.sleep,
    )
    board.lock_path = tmp_path / "phone.lock"
    return board


def result(kwargs, status="completed", memory=None):
    return SimpleNamespace(
        status=status,
        summary="Observed outcome",
        steps=2,
        directory=kwargs["directory"],
        memory=memory or {},
        verification={"status": "verified" if status == "completed" else "unknown"},
        metrics={"physical_actions": 0 if kwargs["observe_only"] else 1},
    )


async def run_board(board):
    await board.start()
    await asyncio.wait_for(board.worker, 3)


def phased_plan(**overrides):
    item = {
        "id": "listen",
        "task": "Start playback",
        "success_criteria": ["Player visible"],
        "hold_seconds": 10,
        "check_interval_seconds": 5,
        "hold_criteria": ["Progress advances between views"],
        "exit_task": "Pause playback",
        "exit_criteria": ["Playback paused"],
    }
    item.update(overrides)
    return Checklist.model_validate(
        {"items": [item], "experiment_id": "capture123"}
    )


async def test_hold_uses_scheduler_and_shared_recovery_budget(tmp_path):
    calls = []

    async def run(task, model, base, **kwargs):
        calls.append(kwargs)
        return result(kwargs, memory={"completed": ["start"]})

    clock = Clock()
    board = make_board(tmp_path, run, clock)
    board.update(phased_plan())
    await run_board(board)
    assert [call["run_context"]["phase"] for call in calls] == [
        "enter",
        "hold_check",
        "hold_check",
        "exit",
    ]
    assert [call["observe_only"] for call in calls] == [False, False, False, False]
    state = board.results["listen"]
    assert board.status == "completed" and clock.now == 10
    assert state["steps"] == 8 and state["check_steps"] == 0
    assert state["metrics"]["physical_actions"] == 4
    assert calls[-1]["memory"] == {"completed": ["start"]}
    assert all(
        call["run_context"]["experiment_id"] == "capture123" for call in calls
    )
    assert all(call["run_context"]["hold_seconds"] == 10 for call in calls)
    assert all(event["run_id"] == board.run_id for event in board.events)
    assert any(
        event["kind"] == "phase_change" and event["phase"] == "hold"
        for event in board.events
    )


async def test_failed_hold_without_exit_resumes_without_repeating_entry(tmp_path):
    phases = []
    failed = False

    async def run(task, model, base, **kwargs):
        nonlocal failed
        phase = kwargs["run_context"]["phase"]
        phases.append(phase)
        if phase == "hold_check" and not failed:
            failed = True
            return result(
                kwargs,
                "blocked",
                {"completed": ["opened", "playing"], "unknown": ["audio"]},
            )
        return result(
            kwargs, memory=kwargs["memory"] or {"completed": ["opened", "playing"]}
        )

    board = make_board(tmp_path, run)
    board.update(phased_plan(exit_task="", exit_criteria=[]))
    await run_board(board)
    assert board.status == "attention"
    assert board.results["listen"]["enter_completed"] is True
    assert board.results["listen"]["hold_elapsed_seconds"] == 5
    memory = board.results["listen"]["memory"]
    restored = make_board(tmp_path, run)
    assert restored.results["listen"]["memory"] == memory
    restored.change_item("listen", "retry")
    await run_board(restored)
    assert phases == ["enter", "hold_check", "resume_check", "hold_check"]
    assert restored.status == "completed"


@pytest.mark.parametrize("exit_status", ["completed", "blocked"])
async def test_failed_hold_runs_exit_but_preserves_failure(tmp_path, exit_status):
    phases = []

    async def run(task, model, base, **kwargs):
        phase = kwargs["run_context"]["phase"]
        phases.append(phase)
        if phase == "hold_check":
            report = result(kwargs, "blocked")
            report.summary = "Cannot confirm playback advancement"
        elif phase == "exit":
            assert "不重启播放" in task
            report = result(kwargs, exit_status, {"current_state": "Player paused"})
            report.summary = "Exit observed separately"
        else:
            report = result(kwargs)
        return report

    board = make_board(tmp_path, run)
    board.update(phased_plan())
    await run_board(board)
    state = board.results["listen"]
    assert phases == ["enter", "hold_check", "exit"]
    assert board.status == "attention" and state["status"] == "blocked"
    assert state["enter_completed"] and not state["hold_completed"]
    assert state["exit_completed"] == (exit_status == "completed")
    assert state["last_error"] == "Cannot confirm playback advancement"
    assert state["hold_failure"]["summary"] == state["last_error"]
    assert state["verification"]["status"] == "unknown"
    assert state["phase_history"][-1]["status"] == exit_status
    assert state["phase_history"][-1]["after_failed_hold"]
    assert board.shared_state["listen"]["result_status"] == "blocked"
    assert state["memory"]["current_state"] == "Player paused"


@pytest.mark.parametrize("interruption", ["stop", "deadline", "disconnected", "error"])
async def test_failed_hold_does_not_exit_after_interruption(tmp_path, interruption):
    clock, phases = Clock(), []

    async def disconnected(*args, **kwargs):
        raise RuntimeError("hardware disconnected")

    async def run(task, model, base, **kwargs):
        phase = kwargs["run_context"]["phase"]
        phases.append(phase)
        if phase != "hold_check":
            return result(kwargs)
        if interruption == "stop":
            board.stop()
        elif interruption == "deadline":
            clock.now = 6
        elif interruption == "disconnected":
            board.status_reader = disconnected
        return result(kwargs, "error" if interruption == "error" else "blocked")

    board = make_board(tmp_path, run, clock)
    board.update(phased_plan(max_runtime_seconds=6))
    await run_board(board)
    assert phases == ["enter", "hold_check"]
    assert not board.results["listen"]["exit_completed"]
    assert board.results["listen"]["status"] != "completed"


async def test_progress_survives_exception_and_restart(tmp_path):
    async def run(task, model, base, **kwargs):
        kwargs["on_event"](
            {
                "event": "progress",
                "memory": {
                    "completed": ["first product"],
                    "remaining": ["second product"],
                },
            }
        )
        raise RuntimeError("provider disconnected")

    board = make_board(tmp_path, run)
    board.update(
        Checklist.model_validate(
            {"items": [{"id": "one", "task": "Browse two products"}]}
        )
    )
    await run_board(board)
    assert board.results["one"]["status"] == "error"
    restored = make_board(tmp_path, run)
    assert restored.results["one"]["memory"]["completed"] == ["first product"]
    assert "provider disconnected" in restored.results["one"]["last_error"]


async def test_cancelled_engine_final_receipts_are_preserved(tmp_path):
    async def run(task, model, base, **kwargs):
        (kwargs["directory"] / "result.json").write_text(
            json.dumps(
                {
                    "memory": {"completed": ["first"]},
                    "metrics": {
                        "attempted_gestures": 2,
                        "acknowledged_gestures": 1,
                        "uncertain_gestures": 1,
                    },
                    "verification": {"status": "unknown"},
                    "summary": "Cancelled after one returned action",
                }
            ),
            encoding="utf-8",
        )
        raise asyncio.CancelledError()

    board = make_board(tmp_path, run)
    board.update(
        Checklist.model_validate({"items": [{"id": "one", "task": "Two actions"}]})
    )
    await board.start()
    with pytest.raises(asyncio.CancelledError):
        await board.worker
    restored = make_board(tmp_path, run)
    state = restored.results["one"]
    assert state["status"] == "interrupted"
    assert state["memory"]["completed"] == ["first"]
    assert state["metrics"]["uncertain_gestures"] == 1
    assert state["phase_history"][-1]["metrics"]["acknowledged_gestures"] == 1
    assert state["phase_history"][-1]["status"] == "interrupted"
    assert (
        state["phase_history"][-1]["ended_at"]
        >= state["phase_history"][-1]["started_at"]
    )
    ended = [event for event in restored.events if event["kind"] == "phase_end"]
    assert len(ended) == 1 and ended[0]["outcome"] == "interrupted"


async def test_pause_time_does_not_count_toward_hold(tmp_path):
    clock = Clock()

    async def run(task, model, base, **kwargs):
        return result(kwargs)

    board = make_board(tmp_path, run, clock)
    paused = False

    async def sleep(seconds):
        nonlocal paused
        clock.now += seconds
        if not paused and clock.now >= 1:
            paused = True
            board.pause()

            async def resume_later():
                await asyncio.sleep(0)
                clock.now += 120
                board.resume()

            asyncio.create_task(resume_later())
        await asyncio.sleep(0)

    board.sleep = sleep
    board.update(
        phased_plan(hold_seconds=5, hold_criteria=[], exit_task="", exit_criteria=[])
    )
    await run_board(board)
    assert board.results["listen"]["hold_elapsed_seconds"] == 5
    assert board.results["listen"]["hold_actual_seconds"] == 5
    assert board.results["listen"]["hold_wall_seconds"] == 125
    assert clock.now == 125
    assert board.status == "completed"


@pytest.mark.parametrize("failure", ["blocked", "exception", "cancelled"])
async def test_hold_records_check_latency_when_check_does_not_complete(
    tmp_path, failure
):
    clock = Clock()

    async def run(task, model, base, **kwargs):
        if kwargs["run_context"]["phase"] == "hold_check":
            clock.now += 7
            if failure == "exception":
                raise RuntimeError("request failed")
            if failure == "cancelled":
                raise asyncio.CancelledError()
            return result(kwargs, "blocked")
        return result(kwargs)

    board = make_board(tmp_path, run, clock)
    board.update(phased_plan())
    await board.start()
    if failure == "cancelled":
        with pytest.raises(asyncio.CancelledError):
            await board.worker
    else:
        await asyncio.wait_for(board.worker, 3)
    restored = make_board(tmp_path, run, clock)
    state = restored.results["listen"]
    assert state["hold_elapsed_seconds"] == 10
    assert state["hold_actual_seconds"] == 12
    assert state["hold_wall_seconds"] == 12
    assert state["hold_completed"] is False
    assert state["status"] != "completed"
    timing = [event for event in restored.events if event["kind"] == "hold_timing"][-1]
    assert timing["hold_actual_seconds"] == 12 and timing["hold_completed"] is False


async def test_check_finishing_after_target_does_not_trigger_redundant_check(tmp_path):
    clock = Clock()
    checks = 0

    async def run(task, model, base, **kwargs):
        nonlocal checks
        if kwargs["run_context"]["phase"] == "hold_check":
            checks += 1
            clock.now += 7
        return result(kwargs)

    board = make_board(tmp_path, run, clock)
    board.update(phased_plan(exit_task="", exit_criteria=[]))
    await run_board(board)
    assert checks == 1
    assert board.results["listen"]["hold_actual_seconds"] == 12
    assert board.results["listen"]["hold_completed"] is True


def test_seeded_order_is_repeatable_and_keeps_dependencies():
    items = [{"id": f"item-{i}", "task": str(i)} for i in range(12)]
    items[-1]["depends_on"] = ["item-0"]
    plan = Checklist.model_validate({"items": items, "shuffle": True, "seed": 42})
    first = execution_order(plan)
    assert first == execution_order(plan)
    assert first != [item["id"] for item in items]
    assert first.index("item-0") < first.index("item-11")
    plan.seed = 7
    assert execution_order(plan) != first


def test_free_text_plan_freezes_unselected_app_skills_and_engine_code():
    plan = Checklist.model_validate(
        {"items": [{"id": "free", "task": "Browse videos"}]}
    )
    snapshot = manifest(plan, "openai/test", ["free"])
    assert snapshot["skills"]["bilibili"]["body"]
    assert snapshot["skills"]["taobao"]["sha256"]
    assert len(json.dumps(snapshot["skills"], ensure_ascii=False)) < 500000
    assert {
        "agent/huawei_task.py",
        "agent/task_memory.py",
        "taskboard/model.py",
    } <= snapshot["code_sha256"].keys()


def test_earlier_dependency_shared_even_beyond_recent_three(tmp_path):
    board = make_board(tmp_path, None)
    items = [{"id": f"item-{i}", "task": str(i), "app_id": "taobao"} for i in range(6)]
    items[-1]["depends_on"] = ["item-0"]
    board.update(Checklist.model_validate({"items": items}))
    board.shared_state = {
        f"item-{i}": {"app_id": "taobao", "summary": str(i)} for i in range(5)
    }
    shared = board._shared_for(board.plan.items[-1])
    assert "item-0" in shared and "item-1" not in shared


def test_large_shared_results_fit_engine_budget_without_losing_dependency_ids(tmp_path):
    board = make_board(tmp_path, None)
    names = ["item-" + str(i).zfill(2) + "a" * 70 for i in range(50)]
    items = [{"id": name, "task": name} for name in names]
    items.append({"id": "last", "task": "Use earlier results", "depends_on": names})
    board.update(Checklist.model_validate({"items": items}))
    board.shared_state = {
        name: {
            "summary": "中" * 3000,
            "app_id": "a" * 80,
            "verification": {"status": "verified", "large": "x" * 2000},
        }
        for name in names
    }
    shared = board._shared_for(board.plan.items[-1])
    assert set(shared) == set(names)
    assert len(json.dumps(shared, ensure_ascii=False)) <= 22000
    assert all(value["summary_truncated"] for value in shared.values())


def test_frozen_context_does_not_evaluate_live_skill(tmp_path, monkeypatch):
    board = make_board(tmp_path, None)
    board.update(
        Checklist.model_validate(
            {"items": [{"id": "one", "task": "task", "app_id": "taobao"}]}
        )
    )
    board.experiment = {"app_contexts": {"one": "frozen-skill"}}

    def unavailable(*args):
        raise OSError("live skill was removed")

    monkeypatch.setattr("touchtrace.taskboard.runner.task_app_context", unavailable)
    assert "frozen-skill" in board._task_text(board.plan.items[0], 0)


def test_entry_prompt_uses_edited_hold_duration_and_defers_exit(tmp_path):
    board = make_board(tmp_path, None)
    board.update(
        phased_plan(
            hold_seconds=47,
            check_interval_seconds=13,
            exit_task="Pause only after hold",
        )
    )
    text = board._task_text(board.plan.items[0], 0)
    assert '"hold_seconds": 47' in text
    assert '"check_interval_seconds": 13' in text
    assert "Pause only after hold" in text
    assert "退出任务也由调度器另行发起，本阶段不要提前退出" in text
    assert "剩余时长足以覆盖保持时长" in text


async def test_blind_export_excludes_goals_labels_model_text_and_private_paths(
    tmp_path,
):
    marker = "SECRET_EXPECTED_LOW_LABEL"

    async def run(task, model, base, **kwargs):
        folder = kwargs["directory"]
        (folder / "frame.jpg").write_bytes(b"raw-camera-image")
        rows = [
            {"event": "start", "task": marker},
            {"event": "model", "content": marker},
            {"event": "frame", "time": 1, "filename": "frame.jpg"},
            {
                "event": "tool_start",
                "time": 2,
                "step": 1,
                "tool": "tap",
                "arguments": {"bbox": [0.1, 0.2, 0.3, 0.4], "note": marker},
            },
            {"event": "tool_end", "time": 3, "step": 1, "text": marker},
            {
                "event": "tool_start",
                "time": 4,
                "step": 2,
                "tool": "app_skill",
                "arguments": {"app_id": marker},
            },
        ]
        (folder / "events.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows), encoding="utf-8"
        )
        return result(kwargs)

    board = make_board(tmp_path, run)
    board.update(Checklist.model_validate({"items": [{"id": marker, "task": marker}]}))
    await run_board(board)
    with zipfile.ZipFile(board.export_observations()) as archive:
        content = "\n".join(
            archive.read(name).decode()
            for name in archive.namelist()
            if not name.endswith(".jpg")
        )
        assert marker not in content and str(tmp_path) not in content
        rows = [
            json.loads(line)
            for line in archive.read("observations.jsonl").decode().splitlines()
        ]
        assert [row["event"] for row in rows] == [
            "frame",
            "action_issued",
            "action_returned",
        ]
        assert archive.read(rows[0]["file"]) == b"raw-camera-image"


@pytest.mark.parametrize(
    "patch",
    [
        {"hold_seconds": -1},
        {"check_interval_seconds": 0},
        {"exit_criteria": ["done"]},
        {"success_criteria": [""]},
    ],
)
def test_invalid_phase_configuration_is_rejected(patch):
    with pytest.raises(ValueError):
        Checklist.model_validate({"items": [{"task": "task", **patch}]})
