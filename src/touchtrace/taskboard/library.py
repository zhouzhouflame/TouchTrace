"""Named reusable plans, stored separately from workbench execution results."""

import json
import time
import uuid
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

from touchtrace.common.logger import write_json_atomic
from touchtrace.taskboard.model import Checklist


class SavedChecklist(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(default_factory=lambda: uuid.uuid4().hex, pattern=r"^[a-f0-9]{32}$")
    name: str = Field(min_length=1, max_length=120)
    created_at: float = Field(default_factory=time.time)
    updated_at: float = Field(default_factory=time.time)
    plan: Checklist

    @field_validator("name")
    @classmethod
    def name_is_nonempty(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("请填写清单名称。")
        return value


class ChecklistLibrary:
    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> list[SavedChecklist]:
        if not self.path.exists():
            return []
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if value.get("schema_version") != 1 or not isinstance(
                value.get("entries"), list
            ):
                raise ValueError("清单库格式不受支持")
            entries = [
                SavedChecklist.model_validate(entry) for entry in value["entries"]
            ]
            if len({entry.id for entry in entries}) != len(entries):
                raise ValueError("清单库包含重复编号")
            return entries
        except (OSError, ValueError, TypeError, AttributeError) as error:
            raise ValueError(f"无法读取清单库 {self.path}: {error}") from error

    def _write(self, entries: list[SavedChecklist]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(
            self.path,
            {"schema_version": 1, "entries": [entry.model_dump() for entry in entries]},
        )

    def list(self) -> list[dict]:
        return [
            {
                "id": entry.id,
                "name": entry.name,
                "created_at": entry.created_at,
                "updated_at": entry.updated_at,
                "item_count": len(entry.plan.items),
                "enabled_count": sum(item.enabled for item in entry.plan.items),
                "max_run_seconds": entry.plan.max_run_seconds,
            }
            for entry in sorted(
                self._read(), key=lambda item: item.updated_at, reverse=True
            )
        ]

    def get(self, identifier: str) -> SavedChecklist:
        for entry in self._read():
            if entry.id == identifier:
                return entry
        raise KeyError("没有找到这份已保存清单。")

    def save(
        self, name: str, plan: Checklist, identifier: str | None = None
    ) -> SavedChecklist:
        entries = self._read()
        previous = next((entry for entry in entries if entry.id == identifier), None)
        if identifier is not None and previous is None:
            raise KeyError("没有找到要更新的清单。")
        entry = SavedChecklist(
            name=name,
            plan=plan.model_copy(deep=True),
            **(
                {"id": previous.id, "created_at": previous.created_at}
                if previous
                else {}
            ),
        )
        self._write(
            [existing for existing in entries if existing.id != entry.id] + [entry]
        )
        return entry

    def rename(self, identifier: str, name: str) -> SavedChecklist:
        entry = self.get(identifier)
        return self.save(name, entry.plan, identifier)

    def delete(self, identifier: str) -> None:
        entries = self._read()
        if not any(entry.id == identifier for entry in entries):
            raise KeyError("没有找到要删除的清单。")
        self._write([entry for entry in entries if entry.id != identifier])
