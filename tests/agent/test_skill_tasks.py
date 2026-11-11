"""Skill task evidence filters, deterministic plans and preview-only HTTP API."""

import json
from unittest.mock import AsyncMock

import httpx
import pytest

from touchtrace.agent import app_catalog
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import ChecklistRunner
from touchtrace.taskboard.server import build_app
from touchtrace.taskboard.skill_tasks import read_skill_tasks


def task(identifier, visual="high", status="verified", modes=None):
    return {
        "id": identifier,
        "title": identifier,
        "scenario_id": identifier,
        "visual_dependence": visual,
        "verification": {
            "status": status,
            "modes": modes if modes is not None else ["hdc"],
            "checked_at": "2026-11-06",
            "evidence": [
                {"path": "evidence/result.json", "scope": "Entry, hold, exit"}
            ],
        },
        "requirements": ["确认目标 App 身份"],
        "item": {
            "task": f"Execute {identifier}",
            "success_criteria": ["目标页面已确认"],
            **(
                {
                    "hold_seconds": 60,
                    "check_interval_seconds": 20,
                    "hold_criteria": ["同一内容继续播放"],
                    "exit_task": "暂停并返回",
                    "exit_criteria": ["暂停状态和返回列表均已确认"],
                }
                if visual == "low"
                else {}
            ),
        },
    }


def write_catalog(root, apps):
    (root / "catalog.json").write_text(
        json.dumps({"apps": [{"id": app_id, "name": app_id} for app_id in apps]}),
        encoding="utf-8",
    )
    for app_id, tasks in apps.items():
        folder = root / "examples" / app_id
        folder.mkdir(parents=True)
        (folder / "tasks.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "app_id": app_id,
                    "version": "1.0",
                    "tasks": tasks,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    write_catalog(
        tmp_path,
        {
            "audio": [task("listen", "low", modes=["hdc", "mechanical"])],
            "video": [task("watch", modes=["mechanical"]), task("browse")],
            "social": [task("read"), task("unproven", status="candidate")],
            "store": [task("login-blocked", status="blocked")],
        },
    )
    monkeypatch.setattr(app_catalog, "CATALOG_DIR", tmp_path)
    return tmp_path


def test_evidence_status_does_not_hide_unverified_tasks_from_review(catalog):
    value = read_skill_tasks()
    assert not value["errors"]
    assert len(value["tasks"]) == 6
    candidate = next(task for task in value["tasks"] if task["id"] == "unproven")
    assert candidate["verification"]["status"] == "candidate"
    assert candidate["skill_source"] is None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda data: data["tasks"][0]["verification"].update(evidence=[]),
        lambda data: data["tasks"][0]["verification"].update(modes=[]),
        lambda data: data["tasks"][0]["verification"].update(checked_at="2026-02-30"),
        lambda data: data.update(app_id="wrong-app"),
        lambda data: data["tasks"].append(data["tasks"][0]),
        lambda data: data["tasks"][0]["item"].update(hold_seconds=30),
    ],
)
def test_bad_manifests_are_reported_and_excluded(catalog, mutation):
    path = catalog / "examples/social/tasks.json"
    data = json.loads(path.read_text("utf-8"))
    mutation(data)
    path.write_text(json.dumps(data), "utf-8")
    value = read_skill_tasks()
    assert len(value["errors"]) == 1 and value["errors"][0]["app_id"] == "social"
    assert not any(task["app_id"] == "social" for task in value["tasks"])


def test_catalog_path_escape_is_never_read(tmp_path):
    (tmp_path / "catalog.json").write_text(
        json.dumps({"apps": [{"id": "../../../external", "name": "External"}]}),
        "utf-8",
    )
    result = read_skill_tasks(tmp_path)
    assert result["tasks"] == []
    assert "超出" in result["errors"][0]["error"]


async def test_http_generation_is_preview_only_and_source_roundtrips(catalog, tmp_path):
    runner = ChecklistRunner(
        tmp_path / "board",
        tmp_path / "logs",
        task_runner=AsyncMock(),
        status_reader=AsyncMock(),
    )
    runner.update(Checklist.model_validate({"items": [{"task": "keep existing"}]}))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(runner)),
        base_url="http://127.0.0.1:8058",
    ) as client:
        response = await client.get("/api/checklist-examples")
        assert response.status_code == 200 and response.json()["tasks"]
        for endpoint in ("/api/checklist-examples/generate", "/api/skill-tasks/generate"):
            response = await client.post(endpoint, json={"seed": 3, "count": 4})
            assert response.status_code == 404
        assert runner.plan.items[0].task == "keep existing"
        runner.task_runner.assert_not_called()
        runner.status_reader.assert_not_called()
    await runner.close()


def test_old_plans_do_not_require_skill_provenance():
    plan = Checklist.model_validate({"items": [{"task": "Free-form instruction"}]})
    assert plan.items[0].skill_source is None
