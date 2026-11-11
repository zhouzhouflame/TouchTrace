import json
import re

import pytest

from touchtrace.agent import app_catalog
from touchtrace.taskboard.model import Checklist


def make_catalog(tmp_path, status="placeholder", body=""):
    (tmp_path / "catalog.json").write_text(
        json.dumps(
            {
                "apps": [
                    {
                        "id": "sample",
                        "name": "Example",
                        "availability": "installed",
                        "verified_scope": "not validated",
                        "scenarios": [
                            {
                                "id": "listen",
                                "title": "Listen",
                                "visual_dependence": "low",
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    folder = tmp_path / "skills/sample"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        f"---\nname: sample\nstatus: {status}\n---\n{body}", encoding="utf-8"
    )


def test_placeholder_never_supplies_instructions_even_if_body_was_added(
    tmp_path, monkeypatch
):
    make_catalog(tmp_path, body="Unfinished instruction must not be loaded")
    monkeypatch.setattr(app_catalog, "CATALOG_DIR", tmp_path)
    skill = app_catalog.read_app_skill("sample")
    assert skill["status"] == "placeholder" and skill["body"] == ""
    assert "Unfinished instruction" not in app_catalog.task_app_context(
        "sample", "listen"
    )


def test_ready_skill_is_scoped_to_selected_app_and_empty_ready_remains_placeholder(
    tmp_path, monkeypatch
):
    make_catalog(tmp_path, status="ready", body="Use the prepared test media.")
    monkeypatch.setattr(app_catalog, "CATALOG_DIR", tmp_path)
    context = app_catalog.task_app_context("sample", "listen")
    assert "Use the prepared test media." in context
    assert "expected_visual_dependence" not in context
    assert app_catalog.task_app_context(None) == ""
    assert "Use the prepared test media." not in app_catalog.task_app_context(
        "unlisted"
    )
    (tmp_path / "skills/sample/SKILL.md").write_text(
        "---\nstatus: ready\n---\n", encoding="utf-8"
    )
    assert app_catalog.read_app_skill("sample")["status"] == "placeholder"


def test_unknown_skill_does_not_become_a_file_path(tmp_path):
    make_catalog(tmp_path)
    with pytest.raises(ValueError, match="目录"):
        app_catalog.read_app_skill("../../private", root=tmp_path)


def test_current_catalog_distinguishes_basic_validation_from_provisional_skills():
    data = app_catalog.read_catalog()
    apps = {a["id"]: a for a in data["apps"]}
    assert apps["taobao"]["availability"] == "verified"
    assert apps["wechat"]["availability"] == "installed"
    assert apps["honor-of-kings"]["availability"] == "planned"
    assert all(a["skill"]["status"] == "ready" for a in apps.values())
    assert all(
        a["skill"]["verification_status"] == "provisional" for a in apps.values()
    )
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", a["skill"]["version"]) for a in apps.values())
    assert all(len(a["skill"]["sha256"]) == 64 for a in apps.values())
    assert {s["visual_dependence"] for s in apps["bilibili"]["scenarios"]} == {
        "high",
        "low",
    }
    assert all(
        s.get("label_basis") == "task_design_inference"
        for a in apps.values()
        for s in a["scenarios"]
    )
    sources = {s["id"] for s in data["sources"]}
    assert all(
        set(s["source_ids"]) <= sources for a in apps.values() for s in a["scenarios"]
    )


def test_skill_hash_changes_when_procedure_changes(tmp_path):
    make_catalog(tmp_path, status="ready", body="Initial procedure")
    before = app_catalog.read_app_skill("sample", root=tmp_path)
    path = tmp_path / "skills/sample/SKILL.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\nNew evidence", encoding="utf-8"
    )
    after = app_catalog.read_app_skill("sample", root=tmp_path)
    assert before["sha256"] != after["sha256"]
    assert before["verification_status"] == "unverified"


def test_no_typing_templates_have_explicit_criteria_and_separate_hold_exit():
    data = app_catalog.read_catalog()
    for app in data["apps"]:
        for scene in app["scenarios"]:
            assert scene["typing_required"] is False
            assert scene["success_criteria"]
            assert scene["input_policy"]
            if scene["hold_seconds"]:
                assert scene["hold_criteria"]
                assert scene["exit_task"] and scene["exit_criteria"]
                assert 0 < scene["check_interval_seconds"] <= scene["hold_seconds"]


def test_catalog_templates_are_valid_checklist_items_and_keep_unicode():
    data = app_catalog.read_catalog()
    phase_fields = (
        "task",
        "success_criteria",
        "hold_seconds",
        "check_interval_seconds",
        "hold_criteria",
        "exit_task",
        "exit_criteria",
    )
    items = [
        {
            "app_id": app["id"],
            "scenario_id": scene["id"],
            "title": scene["title"],
            **{key: scene[key] for key in phase_fields},
        }
        for app in data["apps"]
        for scene in app["scenarios"]
    ]
    plan = Checklist.model_validate({"items": items})
    assert len(plan.items) == len(items)
    assert "???" not in json.dumps(data, ensure_ascii=False)
    assert all(
        any("\u4e00" <= char <= "\u9fff" for char in item.task) for item in plan.items
    )


def test_hot_topic_navigation_and_installation_claims_remain_scoped():
    apps = {a["id"]: a for a in app_catalog.read_catalog()["apps"]}
    for app_id in ("bilibili", "weibo", "douyin"):
        hot = next(s for s in apps[app_id]["scenarios"] if s["id"] == "hot_topic_watch")
        assert hot["support_status"] in {"provisional", "partial_verified"}
        assert "不用普通推荐替代" in hot["task"]
    navigation = next(
        s for s in apps["amap"]["scenarios"] if s["id"] == "simulation_navigation"
    )
    assert "不伪造真实移动或到达" in navigation["task"]
    meeting = apps["tencent-meeting"]
    assert meeting["availability"] == "planned"
    assert meeting["official_availability"]["status"] == "harmonyos_listed"
    assert meeting["verification_evidence"][0]["type"] == "hdc_setup_inspection"

    popular = next(
        s for s in apps["bilibili"]["scenarios"] if s["id"] == "popular_watch"
    )
    assert popular["support_status"] == "basic_verified"
    assert "不同任务" in popular["note"]


def test_missing_or_oversized_skill_has_no_procedure_or_hash(tmp_path):
    make_catalog(tmp_path)
    path = tmp_path / "skills/sample/SKILL.md"
    path.unlink()
    missing = app_catalog.read_app_skill("sample", root=tmp_path)
    assert missing["status"] == "missing" and missing["sha256"] is None
    path.write_text("x" * 65537, encoding="utf-8")
    oversized = app_catalog.read_app_skill("sample", root=tmp_path)
    assert oversized["status"] == "invalid" and oversized["body"] == ""


def test_old_free_text_plans_and_unknown_future_app_ids_are_preserved():
    old = Checklist.model_validate({"items": [{"task": "Open an app"}]})
    assert old.items[0].app_id is None
    future = Checklist.model_validate(
        {
            "items": [
                {"task": "Try this", "app_id": "future-app", "scenario_id": "new-scene"}
            ]
        }
    )
    assert Checklist.model_validate(future.model_dump()).items[0].app_id == "future-app"


@pytest.mark.parametrize("value", ["../secret", "app/path", "app;command"])
def test_plan_rejects_path_shaped_catalog_identifiers(value):
    with pytest.raises(ValueError):
        Checklist.model_validate({"items": [{"task": "test", "app_id": value}]})
