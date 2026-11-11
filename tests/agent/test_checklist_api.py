"""Local UI requests can save drafts; phone execution requires explicit start."""

from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from touchtrace.agent.huawei_task import TaskReport
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import ChecklistRunner
from touchtrace.taskboard.server import build_app


@pytest.fixture
def board(tmp_path):
    async def run(task, model, base, **kwargs):
        return TaskReport("completed", "Visible outcome", 20, kwargs["directory"])

    board = ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        base_url="http://127.0.0.1:9048",
        model="openai/test-model",
        task_runner=AsyncMock(side_effect=run),
        status_reader=AsyncMock(return_value={"ready": True}),
    )
    board.lock_path = tmp_path / "task.lock"
    return board


@pytest.fixture
async def client(board, respx_mock):
    respx_mock.get("http://127.0.0.1:9048/api/status").mock(
        return_value=httpx.Response(
            200, json={"ready": True, "phone_capabilities": {"profile": "huawei"}}
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(board)),
        base_url="http://127.0.0.1:8059",
    ) as client:
        yield client
    await board.close()


async def test_page_and_draft_save_do_not_start_any_phone_action(client, board):
    response = await client.get("/")
    assert (
        response.status_code == 200 and response.headers["cache-control"] == "no-store"
    )
    assert "每项独立计步" in response.text and "批量粘贴" in response.text
    assert response.text.index('id="runSettings"') < response.text.index(
        'id="catalogPanel"'
    )
    assert response.text.count('id="runMinutes"') == 1
    assert 'id="saveSettingsBtn"' in response.text
    plan = {
        "max_run_seconds": 1800,
        "items": [{"task": f"Task {i}", "max_runtime_seconds": 120} for i in range(25)],
    }
    response = await client.put("/api/plan", json=plan)
    assert response.status_code == 200
    snapshot = (await client.get("/api/state")).json()
    assert len(snapshot["items"]) == 25 and all(
        item["max_steps"] == 20 for item in snapshot["items"]
    )
    assert snapshot["model"] == "openai/test-model"
    assert snapshot["plan"]["max_run_seconds"] == 1800
    assert all(item["max_runtime_seconds"] == 120 for item in snapshot["items"])
    board.task_runner.assert_not_called()
    board.status_reader.assert_not_called()


async def test_catalog_and_skill_view_never_query_or_control_hardware(client, board):
    catalog = (await client.get("/api/apps")).json()
    assert catalog["apps"] and catalog["sources"]
    skill = (await client.get("/api/apps/taobao/skill")).json()
    assert skill["status"] == "ready" and skill["body"]
    assert skill["verification_status"] == "provisional"
    assert (await client.get("/api/apps/unknown/skill")).status_code == 404
    board.task_runner.assert_not_called()
    board.status_reader.assert_not_called()


async def test_catalog_association_roundtrips_without_starting_task(client, board):
    app = next(
        a for a in (await client.get("/api/apps")).json()["apps"] if a["id"] == "taobao"
    )
    scenario = app["scenarios"][0]
    item = {
        "task": scenario["task"],
        "app_id": app["id"],
        "scenario_id": scenario["id"],
    }
    result = await client.put("/api/plan", json={"items": [item]})
    assert result.status_code == 200
    saved = result.json()["plan"]["items"][0]
    assert saved["app_id"] == "taobao" and saved["scenario_id"] == scenario["id"]
    assert "淘宝" in board._task_text(board.plan.items[0], 0)
    board.task_runner.assert_not_called()


async def test_only_explicit_start_runs_the_queue(client, board):
    await client.put(
        "/api/plan", json={"items": [{"task": "first"}, {"task": "second"}]}
    )
    response = await client.post("/api/control", json={"action": "start"})
    assert response.status_code == 200
    await board.worker
    snapshot = (await client.get("/api/state")).json()
    assert snapshot["completed"] == 2 and snapshot["total"] == 2
    assert board.task_runner.await_count == 2


@pytest.mark.parametrize(
    "body",
    [
        None,
        [],
        {"action": []},
        {"action": "unknown"},
        {"action": "retry"},
        {"action": "start", "extra": 1},
    ],
)
async def test_bad_controls_never_reach_phone(client, board, body):
    response = await client.post("/api/control", json=body)
    assert response.status_code == 400
    board.task_runner.assert_not_called()


async def test_foreign_browser_origins_and_hosts_cannot_control_the_queue(
    client, board
):
    response = await client.post(
        "/api/control",
        json={"action": "start"},
        headers={"Origin": "https://unrelated.example"},
    )
    assert response.status_code == 403
    response = await client.get("/api/state", headers={"Sec-Fetch-Site": "cross-site"})
    assert response.status_code == 403
    response = await client.get("/", headers={"Host": "unrelated.example"})
    assert response.status_code == 400
    board.task_runner.assert_not_called()


async def test_invalid_plan_does_not_replace_existing_draft(client, board):
    await client.put("/api/plan", json={"items": [{"task": "keep me"}]})
    response = await client.put(
        "/api/plan", json={"items": [{"task": "", "max_steps": 0}]}
    )
    assert response.status_code == 400
    assert board.plan.items[0].task == "keep me"


@pytest.mark.parametrize("steps", [True, "20", 0, 101])
def test_per_item_budget_validation_keeps_runner_contract(steps):
    with pytest.raises(ValidationError):
        Checklist.model_validate({"items": [{"task": "task", "max_steps": steps}]})


def test_duplicate_identifiers_are_rejected():
    with pytest.raises(ValidationError):
        Checklist.model_validate(
            {"items": [{"id": "same", "task": "a"}, {"id": "same", "task": "b"}]}
        )


async def test_phase_fields_roundtrip_and_empty_export_is_explicit(client, board):
    payload = {
        "shuffle": True,
        "seed": 42,
        "experiment_id": "study001",
        "items": [
            {
                "task": "Play a video",
                "success_criteria": ["Player visible"],
                "hold_seconds": 30,
                "check_interval_seconds": 10,
                "hold_criteria": ["Progress advances"],
                "exit_task": "Pause",
                "exit_criteria": ["Paused"],
            }
        ],
    }
    response = await client.put("/api/plan", json=payload)
    assert response.status_code == 200
    saved = response.json()["plan"]
    assert saved["seed"] == 42 and saved["items"][0]["hold_seconds"] == 30
    assert saved["items"][0]["hold_criteria"] == ["Progress advances"]
    assert (await client.get("/api/export/observations")).status_code == 400
    board.task_runner.assert_not_called()


async def test_page_separates_examples_from_agent_skills(client):
    response = await client.get("/")
    assert "应用与任务参考" in response.text
    assert 'id="skillDialog"' not in response.text
    assert 'data-view-skill' not in response.text
    assert "从已验证 Skill 生成清单" not in response.text
    assert 'id="skillTasksPanel"' not in response.text
    assert 'id="scenarioFilter"' not in response.text
