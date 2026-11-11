"""Project-local app scenarios and optional skills for the Huawei checklist.

This catalog is independent of the original iOS skill discovery. Reading it
never queries a phone. Installation evidence is a dated device snapshot.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from touchtrace.agent.engine.skill import parse_frontmatter

CATALOG_DIR = Path(__file__).with_name("app_catalog_data")


def read_catalog(root: Path | None = None) -> dict:
    directory = root or CATALOG_DIR
    data = json.loads((directory / "catalog.json").read_text(encoding="utf-8"))
    for app in data["apps"]:
        info = read_app_skill(app["id"], root=directory, app=app)
        app["skill"] = {
            key: info[key]
            for key in (
                "status",
                "path",
                "message",
                "version",
                "verification_status",
                "sha256",
            )
        }
    return data


def find_app(app_id: str, root: Path | None = None) -> dict | None:
    data = json.loads(
        ((root or CATALOG_DIR) / "catalog.json").read_text(encoding="utf-8")
    )
    return next((app for app in data["apps"] if app["id"] == app_id), None)


def read_app_skill(
    app_id: str, *, root: Path | None = None, app: dict | None = None
) -> dict:
    directory = (root or CATALOG_DIR).resolve()
    app = app or find_app(app_id, directory)
    if app is None:
        raise ValueError("应用不在当前目录中")
    relative = f"skills/{app['id']}/SKILL.md"
    path = (directory / relative).resolve()
    if not path.is_relative_to(directory):
        raise ValueError("应用 skill 路径超出目录")
    result = {
        "path": relative,
        "status": "placeholder",
        "body": "",
        "content": "",
        "version": "unversioned",
        "verification_status": "unverified",
        "sha256": None,
    }
    if not path.is_file():
        return {**result, "status": "missing", "message": "skill 文件尚未创建"}
    if path.stat().st_size > 65536:
        return {**result, "status": "invalid", "message": "skill 超过 64 KiB，未加载"}
    content = path.read_text(encoding="utf-8")
    metadata, body = parse_frontmatter(content)
    ready = metadata.get("status") == "ready" and bool(body.strip())
    verification = metadata.get("verification_status", "unverified")
    return {
        **result,
        "content": content,
        "status": "ready" if ready else "placeholder",
        "body": body.strip() if ready else "",
        "version": metadata.get("version", "unversioned"),
        "verification_status": verification,
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        "message": (
            "初步操作指南；各流程的实测范围以目录说明为准"
            if ready and verification != "verified"
            else "已填写并验证操作指南"
            if ready
            else "skill 占位，操作指南待补充"
        ),
    }


def task_app_context(app_id: str | None, scenario_id: str | None = None) -> str:
    if not app_id:
        return ""
    app = find_app(app_id)
    if app is None:
        return "\n关联应用不在当前目录中；按用户填写的自然语言任务执行。\n"
    scenario = next((s for s in app["scenarios"] if s["id"] == scenario_id), None)
    metadata = {
        "app": app["name"],
        "availability": app["availability"],
        "verified_scope": app["verified_scope"],
        "preparation_status": app.get("preparation_status", "unconfirmed"),
        "preparation_note": app.get("preparation_note"),
        "scenario": scenario["title"] if scenario else None,
        "requirements": scenario.get("requirements") if scenario else None,
        "entry_checkpoint": scenario.get("entry_checkpoint") if scenario else None,
        "exit_checkpoint": scenario.get("exit_checkpoint") if scenario else None,
        "typing_required": scenario.get("typing_required", False) if scenario else None,
        "success_criteria": scenario.get("success_criteria") if scenario else None,
    }
    result = (
        "\n应用与场景参考："
        + json.dumps(metadata, ensure_ascii=False)
        + "\n按当前任务描述执行具体使用活动。"
        "安装信息为历史快照，当前状态以摄像头为准。"
        "目录中的其他示例不是本项任务，不要自行执行。\n"
    )
    skill = read_app_skill(app_id)
    if skill["status"] == "ready":
        result += (
            f"本应用操作参考版本 {skill['version']}，验证状态 {skill['verification_status']}。"
            "ready 仅表示指南可加载，不代表所有流程均已实机验证。"
            "仅在本项任务范围内适用，遇到界面不符时以当前画面为准：\n"
            + skill["body"]
            + "\n"
        )
    else:
        result += (
            "本应用 skill 尚为占位，没有可加载的专用操作步骤；使用通用视觉触控能力。\n"
        )
    return result
