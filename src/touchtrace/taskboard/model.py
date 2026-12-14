"""Editable checklist input; runtime results are owned by the controller."""

import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class SkillTaskSource(BaseModel):
    """The version copied into a draft, not a claim that later edits were tested."""

    model_config = ConfigDict(extra="forbid", strict=True)

    app_id: str = Field(pattern=r"^[a-z0-9_-]+$", max_length=80)
    task_id: str = Field(pattern=r"^[a-z0-9_-]+$", max_length=120)
    version: str = Field(min_length=1, max_length=120)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    task_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    validation_modes: list[Literal["hdc", "mechanical"]] = Field(min_length=1)
    checked_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class ChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    title: str = ""
    task: str
    app_id: str | None = Field(default=None, max_length=80)
    scenario_id: str | None = Field(default=None, max_length=120)
    skill_source: SkillTaskSource | None = None
    max_steps: int = Field(default=20, ge=1, le=100)
    max_runtime_seconds: int = Field(default=0, ge=0, le=86400)
    enabled: bool = True
    success_criteria: list[str] = Field(default_factory=list, max_length=12)
    hold_seconds: int = Field(default=0, ge=0, le=86400)
    screen_off_after_seconds: int = Field(default=0, ge=0, le=86399)
    wake_before_start: bool = False
    check_interval_seconds: int = Field(default=60, ge=5, le=3600)
    hold_criteria: list[str] = Field(default_factory=list, max_length=12)
    exit_task: str = Field(default="", max_length=8000)
    exit_criteria: list[str] = Field(default_factory=list, max_length=12)
    depends_on: list[str] = Field(default_factory=list, max_length=50)

    @field_validator("success_criteria", "hold_criteria", "exit_criteria")
    @classmethod
    def clean_criteria(cls, value: list[str]) -> list[str]:
        if any(not text.strip() or len(text) > 500 for text in value):
            raise ValueError("检查条件不能为空，每条最多 500 字符")
        return [text.strip() for text in value]

    @model_validator(mode="after")
    def phase_contract(self):
        if self.screen_off_after_seconds:
            if self.screen_off_after_seconds >= self.hold_seconds:
                raise ValueError("强制熄屏时间必须小于保持时长")
            if self.hold_criteria or self.exit_task.strip():
                raise ValueError("强制熄屏期间不能配置保持检查或退出动作")
        if self.exit_criteria and not self.exit_task.strip():
            raise ValueError("退出检查条件需要填写退出任务")
        return self

    @field_validator("app_id", "scenario_id")
    @classmethod
    def valid_catalog_id(cls, value: str | None) -> str | None:
        if value is None or value == "":
            return None
        if any(c not in "abcdefghijklmnopqrstuvwxyz0123456789_-" for c in value):
            raise ValueError("应用和场景 ID 只能包含小写字母、数字、下划线和短横线")
        return value

    @field_validator("id")
    @classmethod
    def valid_id(cls, value: str) -> str:
        if (
            not value
            or len(value) > 80
            or any(
                c
                not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
                for c in value
            )
        ):
            raise ValueError("任务 ID 只能包含字母、数字、下划线和短横线")
        return value

    @field_validator("task")
    @classmethod
    def nonempty_task(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("每一项需要填写自然语言任务")
        return value.strip()


class Checklist(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: str = "我的手机任务清单"
    goal: str = ""
    items: list[ChecklistItem] = Field(default_factory=list)
    stop_on_failure: bool = True
    observe_only: bool = False
    long_swipes: bool = True
    max_run_seconds: int = Field(default=0, ge=0, le=86400)
    shuffle: bool = False
    seed: int = Field(default=0, ge=0, le=2147483647)
    experiment_id: str = Field(
        default="", max_length=80, pattern=r"^[A-Za-z0-9_-]*$"
    )

    @field_validator("items")
    @classmethod
    def unique_items(cls, items: list[ChecklistItem]) -> list[ChecklistItem]:
        if len({item.id for item in items}) != len(items):
            raise ValueError("清单中的任务 ID 不能重复")
        return items

    @model_validator(mode="after")
    def valid_dependencies(self):
        previous = set()
        for item in self.items:
            if item.enabled and (item.screen_off_after_seconds or item.wake_before_start):
                if self.observe_only:
                    raise ValueError("仅观察清单不能主动熄屏或唤醒")
                if self.shuffle:
                    raise ValueError("启用熄屏或唤醒时请关闭随机顺序")
            if any(ident not in previous for ident in item.depends_on):
                raise ValueError("依赖项必须是清单中更早的任务，且不能依赖自身")
            previous.add(item.id)
        return self
