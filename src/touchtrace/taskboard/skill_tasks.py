"""Evidence-scoped checklist examples and reproducible, editable checklist seeds."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from touchtrace.agent import app_catalog
from touchtrace.taskboard.model import ChecklistItem, SkillTaskSource

IDENTIFIER = r"^[a-z0-9_-]+$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(StrictModel):
    path: str = Field(min_length=1, max_length=2000)
    scope: str = Field(min_length=1, max_length=2000)


class Verification(StrictModel):
    status: Literal["verified", "candidate", "blocked"]
    modes: list[Literal["hdc", "mechanical"]] = Field(default_factory=list)
    checked_at: str
    evidence: list[Evidence] = Field(default_factory=list)

    @field_validator("checked_at")
    @classmethod
    def iso_date(cls, value: str) -> str:
        if date.fromisoformat(value).isoformat() != value:
            raise ValueError("验证日期需要使用 YYYY-MM-DD")
        return value

    @model_validator(mode="after")
    def evidence_for_verified(self):
        if self.status == "verified" and (not self.modes or not self.evidence):
            raise ValueError("已验证任务需要验证方式及证据")
        if len(set(self.modes)) != len(self.modes):
            raise ValueError("验证方式不能重复")
        return self


class TaskContract(StrictModel):
    task: str
    success_criteria: list[str] = Field(min_length=1, max_length=12)
    max_steps: int = Field(default=28, ge=1, le=100)
    max_runtime_seconds: int = Field(default=360, ge=0, le=86400)
    hold_seconds: int = Field(default=0, ge=0, le=86400)
    check_interval_seconds: int = Field(default=30, ge=5, le=3600)
    hold_criteria: list[str] = Field(default_factory=list, max_length=12)
    exit_task: str = Field(default="", max_length=8000)
    exit_criteria: list[str] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def complete_phase_contract(self):
        ChecklistItem.model_validate(self.model_dump())
        if self.hold_seconds and (
            not self.hold_criteria
            or not self.exit_task.strip()
            or not self.exit_criteria
        ):
            raise ValueError("持续任务需要保持检查、退出动作和退出检查")
        return self


class SkillTask(StrictModel):
    id: str = Field(pattern=IDENTIFIER, max_length=120)
    title: str = Field(min_length=1, max_length=200)
    scenario_id: str = Field(pattern=IDENTIFIER, max_length=120)
    # Optional scenario annotation from older research task manifests.
    visual_dependence: Literal["low", "high"] | None = None
    verification: Verification
    requirements: list[str] = Field(default_factory=list)
    item: TaskContract


class TaskManifest(StrictModel):
    schema_version: Literal[1]
    app_id: str = Field(pattern=IDENTIFIER, max_length=80)
    version: str = Field(min_length=1, max_length=120)
    tasks: list[SkillTask]

    @field_validator("tasks")
    @classmethod
    def unique_ids(cls, value: list[SkillTask]) -> list[SkillTask]:
        if len({task.id for task in value}) != len(value):
            raise ValueError("同一组示例的任务 ID 不能重复")
        return value


def _digest(value: dict) -> str:
    content = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def read_skill_tasks(root: Path | None = None) -> dict:
    """Read only packaged task manifests; never query a phone or follow evidence paths."""
    directory = (root or app_catalog.CATALOG_DIR).resolve()
    catalog = json.loads((directory / "catalog.json").read_text(encoding="utf-8"))
    tasks, errors = [], []
    for app in catalog["apps"]:
        app_id = app["id"]
        relative = f"examples/{app_id}/tasks.json"
        path = (directory / relative).resolve()
        try:
            if not path.is_relative_to(directory):
                raise ValueError("任务清单路径超出 示例目录")
            if not path.is_file():
                continue
            if path.stat().st_size > 262144:
                raise ValueError("单个 示例任务文件超过 256 KiB")
            content = path.read_text(encoding="utf-8")
            manifest = TaskManifest.model_validate_json(content)
            if manifest.app_id != app_id:
                raise ValueError("任务文件的 app_id 与应用目录不一致")
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            for task in manifest.tasks:
                value = task.model_dump()
                source = {
                    "app_id": app_id,
                    "task_id": task.id,
                    "version": manifest.version,
                    "sha256": digest,
                    "task_sha256": _digest(value),
                    "validation_modes": task.verification.modes,
                    "checked_at": task.verification.checked_at,
                }
                # Candidates may lack evidence; they are shown but never copied
                # as an evidence-backed source until verification is complete.
                source = (
                    SkillTaskSource.model_validate(source).model_dump()
                    if task.verification.status == "verified"
                    else None
                )
                item = {
                    **task.item.model_dump(),
                    "title": f"{app['name']} · {task.title}",
                    "app_id": app_id,
                    "scenario_id": task.scenario_id,
                    "skill_source": source,
                }
                if task.requirements:
                    item["task"] = (
                        "执行前确认："
                        + "；".join(task.requirements)
                        + "。\n"
                        + item["task"]
                    )
                tasks.append(
                    {
                        **value,
                        "app_id": app_id,
                        "app_name": app["name"],
                        "manifest_version": manifest.version,
                        "manifest_sha256": digest,
                        "manifest_path": relative,
                        "skill_source": source,
                        "item": item,
                    }
                )
        except (OSError, UnicodeError, ValueError) as error:
            errors.append({"app_id": app_id, "path": relative, "error": str(error)})
    return {"schema_version": 1, "tasks": tasks, "errors": errors}
