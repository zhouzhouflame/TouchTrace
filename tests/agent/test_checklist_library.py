"""Reusable plans retain parameters without inheriting past phone execution."""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import ChecklistRunner
from touchtrace.taskboard.server import build_app


@pytest.fixture
def board(tmp_path):
    return ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        task_runner=AsyncMock(),
        status_reader=AsyncMock(),
    )


@pytest.fixture
async def client(board):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(board)),
        base_url="http://127.0.0.1:8059",
    ) as client:
        yield client


def phased_plan(title="A"):
    return Checklist.model_validate(
        {
            "title": title,
            "goal": "Mixed attention experiment",
            "max_run_seconds": 1800,
            "stop_on_failure": False,
            "observe_only": False,
            "long_swipes": True,
            "shuffle": False,
            "seed": 14,
            "experiment_id": "capture-example",
            "items": [
                {
                    "id": "listen",
                    "task": "Start music",
                    "app_id": "music",
                    "scenario_id": "play_music",
                    "max_steps": 35,
                    "max_runtime_seconds": 600,
                    "success_criteria": ["Player visible"],
                    "hold_seconds": 180,
                    "check_interval_seconds": 60,
                    "hold_criteria": ["Playback remains active"],
                    "exit_task": "Pause playback",
                    "exit_criteria": ["Player paused"],
                },
                {"id": "browse", "task": "Browse feed", "depends_on": ["listen"]},
            ],
        }
    )


async def test_library_saves_multiple_arbitrary_plans_without_replacing_workbench(
    client, board
):
    current = Checklist(items=[{"task": "Keep my current draft"}])
    board.update(current)
    ids = []
    for name in ("Audio and browsing", "Navigation and browsing"):
        plan = phased_plan(name)
        response = await client.post(
            "/api/library", json={"name": name, "plan": plan.model_dump()}
        )
        assert response.status_code == 200
        entry = response.json()["entry"]
        assert entry["plan"] == plan.model_dump()
        assert "results" not in entry and "status" not in entry
        ids.append(entry["id"])
    assert ids[0] != ids[1]
    assert board.plan == current and board.library_id is None
    listing = (await client.get("/api/library")).json()
    assert len(listing["entries"]) == 2
    assert all(entry["max_run_seconds"] == 1800 for entry in listing["entries"])
    board.task_runner.assert_not_called()
    board.status_reader.assert_not_called()


async def test_load_archives_results_preserves_modified_plan_and_resets_context(
    client, board
):
    board.update(phased_plan("Original"))
    original = board.save_library("Original", board.plan)
    board.results["listen"].update(status="completed", attempts=1, summary="Playing")
    board.run_id = "previous-run"
    board.shared_state = {"listen": {"location": "music"}}
    board.plan.goal = "Unsaved change to preserve"
    board._save()
    old_log = (board.logs / "previous-run/checklist.json").read_bytes()
    other = board.save_library("Another", phased_plan("Another"))
    response = await client.post(f"/api/library/{other['id']}/load", json={})
    assert response.status_code == 200
    value = response.json()
    assert value["preserved"]["plan"]["goal"] == "Unsaved change to preserve"
    assert value["preserved"]["id"] not in {original["id"], other["id"]}
    archive = json.loads(Path(value["archive"]).read_text("utf-8"))
    assert archive["results"]["listen"]["status"] == "completed"
    assert (board.logs / "previous-run/checklist.json").read_bytes() == old_log
    assert board.plan == phased_plan("Another")
    assert board.library_id == other["id"] and board.status == "idle"
    assert board.run_id is None and board.shared_state == {}
    assert all(result["status"] == "pending" for result in board.results.values())
    board.task_runner.assert_not_called()
    board.status_reader.assert_not_called()


def test_existing_workbench_is_migrated_once_without_losing_results(board):
    board.update(phased_plan("Original 72-item draft"))
    board.results["listen"].update(status="completed", attempts=2)
    board._save()
    reloaded = ChecklistRunner(board.directory, board.logs)
    assert reloaded.plan == board.plan
    assert reloaded.results == board.results
    assert len(reloaded.library.list()) == 1
    assert reloaded.library.get(reloaded.library_id).plan == board.plan
    again = ChecklistRunner(board.directory, board.logs)
    assert len(again.library.list()) == 1
    assert again.library_id == reloaded.library_id


@pytest.mark.parametrize("status", ["running", "paused", "stopping", "starting"])
async def test_library_mutations_are_rejected_during_active_run(client, board, status):
    entry = board.save_library("A", phased_plan())
    before = board.library.path.read_bytes()
    board.status = status
    for method, suffix, payload in [
        ("POST", "", {"name": "B", "plan": phased_plan("B").model_dump()}),
        (
            "PUT",
            f"/{entry['id']}",
            {"name": "B", "plan": phased_plan("B").model_dump()},
        ),
        ("PATCH", f"/{entry['id']}", {"name": "Renamed"}),
        ("DELETE", f"/{entry['id']}", None),
        ("POST", f"/{entry['id']}/load", {}),
    ]:
        response = await client.request(method, "/api/library" + suffix, json=payload)
        assert response.status_code == 409
        assert board.library.path.read_bytes() == before
        assert board.status == status
    assert (await client.get("/api/library")).status_code == 200
    board.task_runner.assert_not_called()


async def test_update_rename_delete_only_affect_selected_entry(client, board):
    board.update(phased_plan())
    a = board.save_library("A", board.plan)
    b = board.save_library("B", phased_plan("B"))
    changed = phased_plan("Changed")
    changed.max_run_seconds = 3600
    response = await client.put(
        f"/api/library/{a['id']}", json={"name": "A new", "plan": changed.model_dump()}
    )
    assert response.status_code == 200
    assert board.library.get(a["id"]).plan.max_run_seconds == 3600
    assert board.library.get(b["id"]).plan == phased_plan("B")
    assert (
        await client.patch(f"/api/library/{a['id']}", json={"name": "Renamed"})
    ).status_code == 200
    assert board.library.get(a["id"]).name == "Renamed"
    before = board.plan.model_dump()
    assert (await client.delete(f"/api/library/{a['id']}")).status_code == 200
    assert board.plan.model_dump() == before and board.library_id is None
    assert [entry["id"] for entry in board.library.list()] == [b["id"]]


async def test_invalid_plan_or_missing_id_leaves_library_intact(client, board):
    a = board.save_library("A", phased_plan())
    before = board.library.path.read_bytes()
    response = await client.post(
        "/api/library", json={"name": "Bad", "plan": {"items": [{"task": ""}]}}
    )
    assert response.status_code == 400
    assert (
        await client.patch(f"/api/library/{a['id']}", json={"name": " "})
    ).status_code == 400
    assert (await client.post("/api/library/unknown/load", json={})).status_code == 404
    assert board.library.path.read_bytes() == before
    assert not (board.directory / "draft-history").exists()


async def test_corrupt_library_is_not_silently_replaced(client, board):
    board.directory.mkdir(parents=True)
    board.library.path.write_text("broken-json", "utf-8")
    response = await client.post(
        "/api/library", json={"name": "A", "plan": phased_plan().model_dump()}
    )
    assert response.status_code == 400
    assert board.library.path.read_text("utf-8") == "broken-json"


async def test_library_controls_render_without_starting_phone(client, board):
    page = await client.get("/")
    assert page.status_code == 200
    for name in (
        "libraryPanel",
        "librarySelect",
        "libraryLoad",
        "librarySaveAs",
        "libraryUpdate",
        "libraryRename",
        "libraryDelete",
    ):
        assert page.text.count(f'id="{name}"') == 1
    board.task_runner.assert_not_called()
    board.status_reader.assert_not_called()
