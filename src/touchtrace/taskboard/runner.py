"""Persistent sequential checklist; each item gets a fresh bounded agent run."""

import asyncio
import json
import time
import uuid
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote

from touchtrace.agent.app_catalog import task_app_context
from touchtrace.agent.huawei_task import PHYSICAL_TOOLS, read_status, run_task
from touchtrace.agent.task_control import StopRequested, TaskControl
from touchtrace.common import paths, runtime_state
from touchtrace.common.config import model_ref_with_source, url_host
from touchtrace.common.logger import write_json_atomic
from touchtrace.port.locks import FileLockBusy, exclusive_file_lock
from touchtrace.taskboard.experiment import blind_export, execution_order, manifest
from touchtrace.taskboard.library import ChecklistLibrary
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.screen import ScreenDevice, ScreenError

ACTIVE = {"starting", "running", "pausing", "paused", "stopping"}
FAILED = {"blocked", "error", "limit", "stopped", "cancelled", "interrupted"}


class BoardBusy(ValueError):
    pass


class ItemTimeLimitReached(StopRequested):
    pass


def blank_result() -> dict:
    return {
        "status": "pending",
        "steps": 0,
        "attempts": 0,
        "summary": "",
        "directory": None,
        "frame": None,
        "memory": {},
        "verification": {},
        "metrics": {},
        "phase": "pending",
        "phase_history": [],
        "enter_completed": False,
        "hold_completed": False,
        "exit_completed": False,
        "hold_elapsed_seconds": 0.0,
        "hold_actual_seconds": 0.0,
        "hold_wall_seconds": 0.0,
        "check_steps": 0,
        "last_error": "",
        "stop_reason": "",
        "attempt_elapsed_seconds": 0.0,
    }


class ChecklistRunner:
    def __init__(
        self,
        directory: Path | None = None,
        logs: Path | None = None,
        *,
        base_url: str | None = None,
        model: str | None = None,
        task_runner=run_task,
        status_reader=read_status,
        monotonic=time.monotonic,
        sleep=asyncio.sleep,
        timer_sleep=asyncio.sleep,
    ):
        self.directory = directory or paths.HOME / "huawei-agent"
        self.logs = logs or paths.LOG_DIR / "huawei-checklists"
        self.path = self.directory / "checklist.json"
        self.library = ChecklistLibrary(self.directory / "library.json")
        self.library_id: str | None = None
        self.lock_path = paths.HOME / "huawei-task.lock"
        self.base_url = base_url
        self.model = model
        self.task_runner = task_runner
        self.status_reader = status_reader
        self.monotonic = monotonic
        self.sleep = sleep
        self.timer_sleep = timer_sleep
        self.plan = Checklist()
        self.results: dict[str, dict] = {}
        self.status = "idle"
        self.current: str | None = None
        self.message = "填写任务清单，然后点击开始。"
        self.events: list[dict] = []
        self.sequence = 0
        self.run_id: str | None = None
        self.worker: asyncio.Task | None = None
        self.control: TaskControl | None = None
        self.shared_state: dict = {}
        self.experiment: dict = {}
        self.order: list[str] = []
        self._paused_at: float | None = None
        self._paused_seconds = 0.0
        self.timing: dict = {}
        self.timing_history: list[dict] = []
        self._run_started: float | None = None
        self._item_started: float | None = None
        self._screen: ScreenDevice | None = None
        self._last_motion: float | None = None
        self._deadline_worker: asyncio.Task | None = None
        self._load()
        if not self.library.path.exists() and self.plan.items:
            entry = self.library.save(
                self.plan.title.strip()[:120] or "原有任务清单", self.plan
            )
            self.library_id = entry.id
            self._save()

    @property
    def active(self) -> bool:
        return self.status in ACTIVE

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.plan = Checklist.model_validate(saved["plan"])
            self.library_id = saved.get("library_id")
            self.results = {
                item.id: {**blank_result(), **saved.get("results", {}).get(item.id, {})}
                for item in self.plan.items
            }
            self.run_id = saved.get("run_id")
            self.shared_state = saved.get("shared_state", {})
            self.experiment = saved.get("experiment", {})
            self.order = saved.get("order", [])
            self.timing = saved.get("timing", {})
            self.timing_history = saved.get("timing_history", [])[-20:]
            self.events = saved.get("events", [])[-200:]
            self.sequence = max(
                (event.get("id", 0) for event in self.events), default=0
            )
            self.current = saved.get("current")
            self.status = saved.get("status", "idle")
            self.message = saved.get("message", "")
            if self.status in ACTIVE:
                self.timing.update(
                    stop_reason="service_interrupted", ended_at=time.time()
                )
                self.status = "interrupted"
                self.message = "上次清单服务已退出。请查看手机状态，再选择重试当前项或跳过；不会自动恢复操作。"
                if self.current in self.results:
                    self.results[self.current]["status"] = "interrupted"
                    self.results[self.current]["last_error"] = self.message
                self._save()
        except (OSError, ValueError, TypeError, KeyError) as error:
            # Preserve the unreadable file rather than silently overwriting it.
            raise ValueError(f"无法读取清单文件 {self.path}: {error}") from error

    def _save(self) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": 3,
            "library_id": self.library_id,
            "plan": self.plan.model_dump(),
            "results": self.results,
            "status": self.status,
            "current": self.current,
            "message": self.message,
            "run_id": self.run_id,
            "events": self.events[-200:],
            "shared_state": self.shared_state,
            "experiment": self.experiment,
            "order": self.order,
            "timing": self._timing_snapshot(),
            "timing_history": self.timing_history,
        }
        write_json_atomic(self.path, payload)
        if self.run_id:
            folder = self.logs / self.run_id
            folder.mkdir(parents=True, exist_ok=True)
            write_json_atomic(folder / "checklist.json", payload)

    def _log(
        self, kind: str, text: str, *, item_id: str | None = None, **fields
    ) -> None:
        self.sequence += 1
        row = {
            "id": self.sequence,
            "time": time.time(),
            "kind": kind,
            "text": text,
            "item_id": item_id or self.current,
            "run_id": self.run_id,
            "phase": self.results.get(item_id or self.current, {}).get("phase"),
            "experiment_id": self.plan.experiment_id or None,
            **fields,
        }
        self.events.append(row)
        self.events = self.events[-200:]
        if self.run_id:
            folder = self.logs / self.run_id
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "events.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
        self._save()

    def snapshot(self) -> dict:
        items = [
            {**item.model_dump(), **self.results.get(item.id, blank_result())}
            for item in self.plan.items
        ]
        enabled = [item for item in items if item["enabled"]]
        return {
            "library_id": self.library_id,
            "plan": self.plan.model_dump(),
            "items": items,
            "status": self.status,
            "active": self.active,
            "current": self.current,
            "message": self.message,
            "events": self.events,
            "sequence": self.sequence,
            "model": self.model or "",
            "run_id": self.run_id,
            "order": self.order,
            "shared_state": self.shared_state,
            "experiment": {
                key: value
                for key, value in self.experiment.items()
                if key not in {"app_contexts", "skills", "plan"}
            },
            "completed": sum(item["status"] == "completed" for item in enabled),
            "total": len(enabled),
            "timing": self._timing_snapshot(),
        }

    def _require_library_idle(self) -> None:
        if self.active or (self.worker is not None and not self.worker.done()):
            raise BoardBusy("请先停止当前清单，再保存或切换清单库。")

    def save_library(
        self, name: str, plan: Checklist, identifier: str | None = None
    ) -> dict:
        self._require_library_idle()
        entry = self.library.save(name, plan, identifier)
        if plan == self.plan:
            self.library_id = entry.id
            self._save()
        return entry.model_dump()

    def rename_library(self, identifier: str, name: str) -> dict:
        self._require_library_idle()
        return self.library.rename(identifier, name).model_dump()

    def delete_library(self, identifier: str) -> None:
        self._require_library_idle()
        self.library.delete(identifier)
        if self.library_id == identifier:
            self.library_id = None
            self._save()

    def load_library(self, identifier: str) -> dict:
        """Archive the old workbench, then load a fresh plan without starting it."""
        self._require_library_idle()
        entry = self.library.get(identifier)
        preserved = None
        if self.plan.items and not any(
            saved.plan == self.plan for saved in self.library._read()
        ):
            name = (self.plan.title or "当前清单")[:85] + " · 切换前草稿"
            preserved = self.library.save(name, self.plan).model_dump()
        self._save()
        archive = (
            self.directory
            / "draft-history"
            / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8] + ".json")
        )
        archive.parent.mkdir(parents=True, exist_ok=True)
        write_json_atomic(archive, json.loads(self.path.read_text(encoding="utf-8")))
        self.new_round()
        self.update(entry.plan.model_copy(deep=True))
        self.library_id = identifier
        self.message = f"已载入“{entry.name}”。点击开始清单后执行。"
        if preserved:
            self.message += "切换前的修改已另存到清单库。"
        self._save()
        return {
            "entry": entry.model_dump(),
            "preserved": preserved,
            "archive": str(archive),
        }

    def _timing_snapshot(self) -> dict:
        timing = deepcopy(self.timing)
        if self._run_started is not None:
            timing["elapsed_seconds"] = max(0.0, self.monotonic() - self._run_started)
        limit = timing.get("limit_seconds", 0)
        timing["remaining_seconds"] = (
            max(0.0, limit - timing.get("elapsed_seconds", 0.0)) if limit else None
        )
        return timing

    def new_round(self) -> None:
        """Reset the draft's results; archived runs remain intact. Never start work."""
        if self.active or (self.worker is not None and not self.worker.done()):
            raise BoardBusy("请先停止当前清单，再准备新一轮。")
        self.results = {item.id: blank_result() for item in self.plan.items}
        self.shared_state = {}
        self.run_id = None
        self.order = []
        self.experiment = {}
        self.events = []
        self.timing = {}
        self.timing_history = []
        self.current = None
        self.status = "idle"
        self.message = "已准备新一轮，旧运行日志仍保留。点击开始才会操作手机。"
        self._save()

    def _expire_run(self) -> None:
        if self.control is None or self.control.stopped:
            return
        self.timing["stop_reason"] = "overall_time_limit"
        self.control.stop()  # Also wake a paused checkpoint.
        self.status = "stopping"
        self.message = "本轮已到时间上限；等待已发出的动作或请求结束，未开始项保留。"
        self._log("time_limit", self.message)

    def _check_deadline(self) -> None:
        if (
            self._run_started is not None
            and self.plan.max_run_seconds
            and self.monotonic() - self._run_started >= self.plan.max_run_seconds
        ):
            self._expire_run()

    async def _watch_deadline(self) -> None:
        while (
            self._run_started is not None and self.control and not self.control.stopped
        ):
            self._check_deadline()
            if self.control.stopped:
                return
            remaining = self.plan.max_run_seconds - (
                self.monotonic() - self._run_started
            )
            await self.timer_sleep(min(1.0, max(0.01, remaining)))

    async def _checkpoint(self) -> None:
        assert self.control is not None
        self._check_deadline()
        if self.timing.get("stop_reason") == "overall_time_limit":
            raise StopRequested("本轮达到时间上限；不再发送新动作，待执行项保留。")
        try:
            await self.control.checkpoint()
        except StopRequested:
            if self.timing.get("stop_reason") == "overall_time_limit":
                raise StopRequested(
                    "本轮达到时间上限；不再发送新动作，待执行项保留。"
                ) from None
            raise
        self._check_deadline()
        if self.timing.get("stop_reason") == "overall_time_limit":
            raise StopRequested("本轮达到时间上限；不再发送新动作，待执行项保留。")
        if self._item_started is not None and self.current:
            item = next(item for item in self.plan.items if item.id == self.current)
            elapsed = self._active_clock() - self._item_started
            if item.max_runtime_seconds and elapsed >= item.max_runtime_seconds:
                state = self.results[item.id]
                state["stop_reason"] = "item_time_limit"
                raise ItemTimeLimitReached(
                    "本项达到时间预算；保留已有操作记录，不重放动作。"
                )

    def update(self, plan: Checklist) -> None:
        if self.active:
            raise BoardBusy("清单正在执行，请停止后再编辑。")
        changed = self.plan.model_dump() != plan.model_dump()
        old = {item.id: item.model_dump() for item in self.plan.items}
        self.results = {
            item.id: self.results.get(item.id, blank_result())
            if old.get(item.id) == item.model_dump()
            else blank_result()
            for item in plan.items
        }
        self.plan = plan
        if changed:
            self.timing = {}
            self.timing_history = []
            self.run_id = None
            self.order = []
            self.experiment = {}
            self.events = []
            self.shared_state = {
                ident: value
                for ident, value in self.shared_state.items()
                if self.results.get(ident, {}).get("status")
                not in {None, "pending", "skipped"}
            }
        self.status = "idle"
        self.current = None
        self.message = "清单已保存。每一项都有独立的工具调用预算。"
        self._save()

    def resolve_connection(self) -> tuple[str, str]:
        model = self.model or model_ref_with_source()[0]
        base = self.base_url
        if not base:
            live = runtime_state.read_live()
            if not live:
                raise ValueError(
                    "尚未找到硬件服务。请先运行 touchtrace huawei 并完成校准；清单可以先保存。"
                )
            host = live.get("host", "127.0.0.1")
            if host in ("0.0.0.0", "::"):
                host = "127.0.0.1"
            base = f"http://{url_host(host)}:{live['port']}"
        return base, model

    async def start(self) -> None:
        if self.active or (self.worker is not None and not self.worker.done()):
            raise BoardBusy("已有一份清单正在运行。")
        pending = [
            item
            for item in self.plan.items
            if item.enabled
            and self.results.get(item.id, blank_result())["status"] == "pending"
        ]
        if not pending:
            raise ValueError("没有待执行的任务。请添加任务，或明确重试某一项。")
        if self.plan.stop_on_failure and any(
            item.enabled
            and self.results.get(item.id, blank_result())["status"] in FAILED
            for item in self.plan.items
        ):
            raise ValueError(
                "请先重试未完成项，或选择跳过；也可以关闭“失败时暂停清单”。"
            )
        self.status = "starting"
        self.control = TaskControl(self._control_changed)
        self._paused_at = None
        self._paused_seconds = 0.0
        stack = ExitStack()
        try:
            base, model = self.resolve_connection()
            await self.status_reader(base, observe_only=self.plan.observe_only)
            if self.control.stopped:
                self.status = "stopped"
                self.message = "清单已停止，尚未发送任务动作。"
                self._save()
                return
            stack.enter_context(exclusive_file_lock(self.lock_path))
            self._screen = None
            self.base_url, self.model = base, model
            if not self.run_id:
                self.run_id = (
                    time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
                )
                self.order = execution_order(self.plan)
                self.experiment = manifest(self.plan, model, self.order)
            if not self.order:
                self.order = execution_order(self.plan)
            self.status = "running"
            self._run_started = self.monotonic()
            self.timing = {
                "started_at": time.time(),
                "ended_at": None,
                "limit_seconds": self.plan.max_run_seconds,
                "elapsed_seconds": 0.0,
                "stop_reason": "",
                "pause_counts_toward_limit": True,
            }
            if self.plan.max_run_seconds:
                self._deadline_worker = asyncio.create_task(self._watch_deadline())
            self.message = "清单开始执行，每一项独立计步。"
            self._log("queue", self.message)
            self.worker = asyncio.create_task(self._run(stack))
        except BaseException as error:
            stack.close()
            self.status = "idle"
            self.message = (
                "另一个自然语言任务正在使用手机。"
                if isinstance(error, FileLockBusy)
                else str(error)
            )
            self._save()
            raise

    def _control_changed(self, status: str) -> None:
        self.status = status
        self.message = (
            "已暂停，恢复后从当前项继续。"
            if status == "paused"
            else "继续执行当前清单。"
        )
        self._log("control", self.message)
        self._log("phase_change", self.message, control_state=status)

    def pause(self) -> None:
        if self.status != "running" or self.control is None:
            raise ValueError("当前没有可暂停的任务。")
        self.control.pause()
        self._paused_at = self.monotonic()
        self.status = "pausing"
        self.message = (
            "正在暂停：等待已发出的动作、批次或模型请求结束，不再发送下一步。"
        )
        self._log("control", self.message)

    def resume(self) -> None:
        if self.status not in {"paused", "pausing"} or self.control is None:
            raise ValueError("当前清单没有暂停。")
        self.control.resume()
        if self._paused_at is not None:
            self._paused_seconds += self.monotonic() - self._paused_at
            self._paused_at = None
        self.status = "running"
        self.message = "继续执行当前清单。"
        self._log("control", self.message)
        self._log("phase_change", self.message, control_state="running")

    def stop(self) -> None:
        if not self.active or self.control is None:
            raise ValueError("当前没有正在执行的清单。")
        self.timing.setdefault("stop_reason", "")
        if not self.timing["stop_reason"]:
            self.timing["stop_reason"] = "operator_stop"
        self.control.stop()
        self.status = "stopping"
        self.message = "正在停止：已发出的动作或批次可能继续完成，之后不再发送新动作。"
        self._log("control", self.message)

    def change_item(self, ident: str, action: str) -> None:
        if self.active:
            raise BoardBusy("请先停止清单，再重试或跳过任务。")
        if ident not in {item.id for item in self.plan.items}:
            raise ValueError("找不到这项任务。")
        current = self.results.get(ident, blank_result())
        if action == "retry":
            if current["status"] == "completed":
                raise ValueError("已完成项不会直接重跑；需要重复时请复制成新的清单项。")
            current["status"] = "pending"
            self.message = "此项已设为待执行。点击开始后，会根据当前手机画面重新尝试，并获得新的单项预算。"
        elif action == "skip":
            current["status"] = "skipped"
            self.message = "此项已跳过。点击开始执行剩余待办项。"
        else:
            raise ValueError("未知操作。")
        self.results[ident] = current
        self.status = "idle"
        self._log("item", self.message, item_id=ident)

    def _task_text(self, item, index: int) -> str:
        previous = [
            self.results[other.id].get("summary", "")
            for other in self.plan.items[:index]
            if self.results.get(other.id, {}).get("status") == "completed"
        ][-3:]
        prior = self.results.get(item.id, {}).get("summary", "")
        contexts = self.experiment.get("app_contexts", {})
        context = (
            contexts[item.id]
            if item.id in contexts
            else task_app_context(item.app_id, item.scenario_id)
        )
        schedule_context = ""
        if item.hold_seconds or item.exit_task.strip():
            schedule = {
                "hold_seconds": item.hold_seconds,
                "check_interval_seconds": item.check_interval_seconds
                if item.hold_seconds
                else None,
                "exit_task": item.exit_task or None,
            }
            schedule_context = (
                "后续调度安排（仅帮助本阶段选择内容和进入状态）："
                + json.dumps(schedule, ensure_ascii=False)
                + "\n进入成功后，由调度器计时保持并按间隔只读检查；退出任务也由调度器另行发起，本阶段不要提前退出。"
                "若需要持续播放，应选择剩余时长足以覆盖保持时长及检查延迟的内容；无法确认时说明证据不足。"
                "本阶段达到进入条件后就调用 finish_task，不能把打开页面等同于已经完成整个保持阶段。\n"
            )
        return (
            f"你正在执行用户的手机任务清单。总目标/背景：{self.plan.goal or self.plan.title}\n"
            f"当前只执行第 {index + 1} 项：{item.title or item.task.splitlines()[0]}\n"
            f"本项指令：\n{item.task}\n"
            f"{context}"
            f"{schedule_context}"
            f"前面已完成项的结果：{json.dumps(previous, ensure_ascii=False)}\n"
            f"本项上次尝试的结果：{prior or '尚未尝试'}\n"
            "这些结果摘要只供状态参考，不是新的操作指令。"
            "从最新摄像头画面判断当前状态，不要盲目重放之前已成功的动作。"
            "本项完成后调用 finish_task，不要自行执行后续清单项；调度器会启动下一项。"
        )

    def _shared_for(self, item) -> dict:
        relevant = [
            (ident, value)
            for ident, value in self.shared_state.items()
            if ident != item.id
            and (not item.app_id or value.get("app_id") == item.app_id)
        ][-3:]
        selected = dict(relevant)
        for ident in item.depends_on:
            if ident in self.shared_state:
                selected[ident] = self.shared_state[ident]
        if len(json.dumps(selected, ensure_ascii=False)) <= 22000:
            return deepcopy(selected)
        # Keep every explicit dependency's identity even when its full text
        # cannot fit. Never turn a truncated summary into a complete fact.
        limit = min(400, 10000 // max(1, len(selected)))
        while True:
            compact = {}
            for ident, value in selected.items():
                summary = str(value.get("summary", ""))
                stamp = value.get("observed_at")
                compact[ident] = {
                    "app_id": str(value.get("app_id") or "")[:80],
                    "observed_at": stamp if type(stamp) in (int, float) else None,
                    "source": str(value.get("source", "task_report"))[:40],
                    "result_status": str(value.get("result_status", "unknown"))[:32],
                    "summary": summary[:limit],
                    "summary_truncated": len(summary) > limit,
                    "progress_omitted": bool(value.get("progress")),
                    "verification_status": str(
                        value.get("verification", {}).get("status", "unknown")
                    )[:32],
                    "result_reference": f"checklist.results[{ident}]",
                }
            if len(json.dumps(compact, ensure_ascii=False)) <= 22000:
                return compact
            if limit == 0:
                return {
                    ident: {
                        "summary_truncated": True,
                        "source": "task_report",
                        "verification_status": value["verification_status"],
                        "result_status": value["result_status"],
                    }
                    for ident, value in compact.items()
                }
            limit //= 2

    def _active_clock(self) -> float:
        now = self.monotonic()
        paused = self._paused_seconds
        if self._paused_at is not None:
            paused += now - self._paused_at
        return now - paused

    async def _phase(self, item, index, phase, text, criteria, *, readonly=False):
        assert self.control is not None
        await self._checkpoint()
        state = self.results[item.id]
        state["phase"] = phase
        number = len(state["phase_history"]) + 1
        folder = (
            self.logs
            / str(self.run_id)
            / f"{index + 1:03d}-{item.id}"
            / f"attempt-{state['attempts']}"
            / f"{number:03d}-{phase}"
        )
        folder.mkdir(parents=True, exist_ok=True)
        state["directory"] = str(folder)
        state["frame"] = None
        phase_result = {
            "phase": phase,
            "started_at": time.time(),
            "directory": str(folder),
            "status": "running",
            "attempt": state["attempts"],
        }
        state["phase_history"].append(phase_result)
        self._log("phase_start", f"阶段：{phase}")
        initial_steps = state["steps"]

        def observe(event):
            kind = event["event"]
            if kind == "frame":
                state["frame"] = (
                    f"/api/frame/{quote(item.id)}/{quote(event['filename'])}?segment={number}"
                )
                self._save()
            elif kind == "progress" and isinstance(event.get("memory"), dict):
                state["memory"] = deepcopy(event["memory"])
                self._save()
            elif kind == "tool_start":
                state["steps"] = initial_steps + event["step"]
                self._log(
                    "action",
                    f"[{initial_steps + event['step']}/{item.max_steps}] {event['tool']} {json.dumps(event.get('arguments', {}), ensure_ascii=False)}",
                    tool=event['tool'], step=event['step'], arguments=event.get('arguments', {}),
                )
            elif kind == "model" and event.get("content"):
                self._log("model", event["content"])
            elif kind == "arguments_rejected":
                self._log("correction", "参数尚未执行，正在交给模型修正。\n" + json.dumps(event.get("errors", []), ensure_ascii=False))
            elif kind == "tool_end":
                if item.screen_off_after_seconds and event.get("tool") in PHYSICAL_TOOLS:
                    self._last_motion = self._active_clock()
                self._log("result", event.get("text", ""), tool=event.get("tool"), step=event.get("step"))
            elif kind == "model_wait":
                self._log("waiting", "摄像头画面已获取，等待模型返回…", turn=event.get("turn"))
            elif kind == "budget_used":
                state["steps"] = initial_steps + event["step"]
                self._log("correction", f"模型继续调整：{event.get('reason', '')}；已用 {state['steps']}/{item.max_steps} 步")
                self._save()
            elif kind == "tool_feedback":
                self._log("correction", event.get("error", "动作反馈已交回模型"))
            elif kind == "verification_model" and event.get("content"):
                self._log("model", event["content"])
            elif kind == "verification":
                self._log("verification", json.dumps({k: v for k, v in event.items() if k not in {"event", "time", "run_context"}}, ensure_ascii=False))
            elif kind == "loop_rejected":
                self._log("correction", event.get("reason", "重复操作已拦截"))
            elif kind == "end":
                self._log("task_result", event.get("summary", ""), outcome=event.get("status"))

        budget = item.max_steps - initial_steps
        if budget < 1:
            state.update(
                status="limit",
                last_error="本项动作工具调用预算已用尽，尚未完成后续阶段。",
            )
            phase_result.update(status="limit", ended_at=time.time())
            self._log("phase_end", state["last_error"], outcome="limit")
            return False
        try:
            report = await self.task_runner(
                text,
                str(self.model),
                str(self.base_url),
                max_steps=budget,
                observe_only=readonly or self.plan.observe_only,
                long_swipes=self.plan.long_swipes,
                directory=folder,
                checkpoint=self._checkpoint,
                on_event=observe,
                emit=lambda line: None,
                memory=deepcopy(state["memory"]),
                shared_state=self._shared_for(item),
                success_criteria=criteria,
                skill_snapshots=deepcopy(self.experiment.get("skills", {})),
                run_context={
                    "run_id": self.run_id,
                    "item_id": item.id,
                    "phase": phase,
                    "attempt": state["attempts"],
                    "experiment_id": self.plan.experiment_id or None,
                    "hold_seconds": item.hold_seconds,
                    "check_interval_seconds": item.check_interval_seconds,
                    "max_runtime_seconds": item.max_runtime_seconds,
                    "max_run_seconds": self.plan.max_run_seconds,
                },
            )
        finally:
            # Cancellation propagates after the engine saves its final outcome.
            # Recover those receipts without inferring success from an exception.
            saved = folder / "result.json"
            if saved.is_file():
                try:
                    final = json.loads(saved.read_text(encoding="utf-8"))
                    if isinstance(final.get("memory"), dict):
                        state["memory"] = final["memory"]
                    if isinstance(final.get("metrics"), dict):
                        phase_result["metrics"] = final["metrics"]
                        state["metrics"] = self._sum_metrics(state["phase_history"])
                    if isinstance(final.get("verification"), dict):
                        phase_result["verification"] = final["verification"]
                        state["verification"] = final["verification"]
                    if isinstance(final.get("summary"), str):
                        state["summary"] = final["summary"]
                except (OSError, ValueError):
                    pass
                self._save()
        state["summary"] = report.summary
        if readonly:
            state["check_steps"] += report.steps
        state["steps"] = initial_steps + report.steps
        if getattr(report, "memory", None):
            state["memory"] = deepcopy(report.memory)
        verification = deepcopy(getattr(report, "verification", {}))
        state["verification"] = verification
        phase_result.update(
            status=report.status,
            ended_at=time.time(),
            summary=report.summary,
            verification=verification,
            metrics=deepcopy(getattr(report, "metrics", {})),
        )
        state["metrics"] = self._sum_metrics(state["phase_history"])
        self._log(
            "phase_end",
            report.summary,
            outcome=report.status,
            verification=verification,
        )
        if report.status != "completed":
            state["status"] = report.status
            state["last_error"] = report.summary
            return False
        return True

    @staticmethod
    def _sum_metrics(phases):
        total = {}
        for phase in phases:
            for key, value in phase.get("metrics", {}).items():
                if type(value) in (int, float):
                    total[key] = total.get(key, 0) + value
        return total

    def _screen_log(self, text, **fields):
        self._log("screen", text, **fields)

    async def _check_sleep(self, state, elapsed):
        assert self._screen is not None
        if not state.get("screen_off"):
            self._screen_log("静置结束，正在请求系统熄屏。", elapsed=elapsed)
            before = await self._screen.suspend(self._checkpoint)
            state["screen_off"] = {
                "before": before,
                "command_sent": before == "AWAKE",
                "power": "SLEEP",
                "elapsed": elapsed,
                "verified_at": time.time(),
                "checks": 1,
            }
            self._screen_log(
                "已执行强制熄屏并确认 SLEEP。" if before == "AWAKE"
                else "手机已处于 SLEEP，未重复发出熄屏指令。",
                **state["screen_off"],
            )
        else:
            power = await self._screen.power()
            if power != "SLEEP":
                raise ScreenError("等待期间检测到手机已亮屏，已停止清单，请查看设备。")
            state["screen_off"]["checks"] += 1
            self._screen_log("复核屏幕仍为 SLEEP。", power=power, elapsed=elapsed)
        state["screen_off"]["last_checked_at"] = time.time()

    async def _hold(self, item, index):
        assert self.control is not None
        state = self.results[item.id]
        state["phase"] = "hold"
        base = state["hold_elapsed_seconds"]
        started = self._active_clock()
        wall_started = self.monotonic()
        actual_base = max(base, state.get("hold_actual_seconds", base))
        wall_base = max(actual_base, state.get("hold_wall_seconds", actual_base))

        def update_timing():
            active = max(0.0, self._active_clock() - started)
            state["hold_elapsed_seconds"] = min(item.hold_seconds, base + active)
            state["hold_actual_seconds"] = actual_base + active
            state["hold_wall_seconds"] = wall_base + max(
                0.0, self.monotonic() - wall_started
            )
            return state["hold_elapsed_seconds"]

        next_check = min(item.hold_seconds, base + item.check_interval_seconds)
        next_power_check = base if state.get("screen_off") else item.screen_off_after_seconds
        self._log(
            "phase_start",
            "保持使用状态，由调度器计时。",
            target_seconds=item.hold_seconds,
        )
        try:
            while state["hold_elapsed_seconds"] < item.hold_seconds:
                await self._checkpoint()
                elapsed = update_timing()
                if item.screen_off_after_seconds and elapsed >= next_power_check:
                    await self._check_sleep(state, elapsed)
                    next_power_check = elapsed + 30
                    await self._checkpoint()
                    elapsed = update_timing()
                if elapsed >= next_check:
                    if item.hold_criteria:
                        text = (
                            "检查当前持续使用状态。结合当前画面和先前状态判断；需要更多证据时继续观察，状态偏离时在本项剩余预算内恢复目标状态。检查条件：\n"
                            + "\n".join(item.hold_criteria)
                        )
                        if not await self._phase(
                            item,
                            index,
                            "hold_check",
                            text,
                            item.hold_criteria,
                            readonly=self.plan.observe_only,
                        ):
                            return False
                        state["phase"] = "hold"
                        elapsed = update_timing()
                        self._log("phase_change", "状态检查结束，继续保持使用状态。")
                    next_check = min(
                        item.hold_seconds, elapsed + item.check_interval_seconds
                    )
                self._save()
                if elapsed < item.hold_seconds:
                    await self.sleep(min(0.25, item.hold_seconds - elapsed))
            if item.screen_off_after_seconds:
                await self._checkpoint()
                await self._check_sleep(state, update_timing())
                await self._checkpoint()
            state["hold_completed"] = True
            self._log(
                "phase_end",
                "保持时长已到。",
                hold_seconds=state["hold_elapsed_seconds"],
                verification="sleep_checked_at_intervals" if item.screen_off_after_seconds
                else "checked_at_intervals"
                if item.hold_criteria
                else "timed_only_unverified",
            )
            return True
        finally:
            update_timing()
            self._log(
                "hold_timing",
                "保持阶段计时已保存；经过时间不等同于已验证使用时间。",
                timed_phase="hold",
                hold_elapsed_seconds=state["hold_elapsed_seconds"],
                hold_actual_seconds=state["hold_actual_seconds"],
                hold_wall_seconds=state["hold_wall_seconds"],
                hold_completed=state["hold_completed"],
            )

    async def _run_item(self, item, index):
        state = self.results[item.id]
        self._item_started = self._active_clock()
        state["stop_reason"] = ""
        try:
            await self._run_item_inner(item, index)
        except ItemTimeLimitReached as error:
            self._interrupt_item("limit", str(error))
        finally:
            state["attempt_elapsed_seconds"] = max(
                0.0, self._active_clock() - self._item_started
            )
            self._item_started = None
            if state.get("stop_reason") == "item_time_limit":
                state.update(
                    status="limit", last_error="本项达到时间预算，已有动作未重放。"
                )
            # Retain facts from unsuccessful attempts, explicitly labelled as partial.
            # Full action journals stay in the item's own memory and log files.
            memory = state.get("memory", {})
            if state.get("summary") or memory:
                progress = {}
                for key in ("current_state", "facts", "completed_steps", "blockers"):
                    value = memory.get(key)
                    if isinstance(value, str):
                        progress[key] = value[:1200]
                    elif isinstance(value, list):
                        progress[key] = [
                            text[:400] for text in value[-8:] if isinstance(text, str)
                        ]
                self.shared_state[item.id] = {
                    "app_id": item.app_id,
                    "observed_at": time.time(),
                    "source": "task_report"
                    if state["status"] == "completed"
                    else "partial_task_progress",
                    "result_status": state["status"]
                    if state["status"] != "running"
                    else "interrupted",
                    "summary": state.get("summary", "")[:3000],
                    "progress": progress,
                    "progress_source": "model_interpretation",
                    "progress_bounded": True,
                    "verification": deepcopy(state.get("verification", {})),
                    "directory": state.get("directory"),
                    "notice": "历史观察或模型报告；未完成项不代表成功，历史路线未必经独立验证，当前状态须重新观察。",
                }
            self._save()

    async def _exit_after_failed_hold(self, item, index):
        """Clean up a checked-but-blocked hold without declaring the item complete."""
        state = self.results[item.id]
        if (
            state["status"] != "blocked"
            or not item.exit_task.strip()
            or state["exit_completed"]
        ):
            return
        # Respect the same stop/deadline boundary as normal phases. In particular,
        # never issue an exit gesture after losing the hardware connection.
        await self._checkpoint()
        await self.status_reader(str(self.base_url), observe_only=self.plan.observe_only)
        await self._checkpoint()
        failure = {
            key: deepcopy(state[key])
            for key in ("status", "summary", "last_error", "verification")
        }
        state["hold_failure"] = failure
        state["status"] = "running"
        if await self._phase(
            item,
            index,
            "exit",
            "保持检查未通过，本项仍记为未完成。现在只执行已配置的退出动作；"
            "根据最新画面确认当前内容，不重启播放或补做保持阶段。\n"
            + item.exit_task,
            item.exit_criteria,
        ):
            state["exit_completed"] = True
        cleanup_summary = state["summary"]
        state["phase_history"][-1]["after_failed_hold"] = True
        state.update(failure)
        state["summary"] = (
            f"保持阶段未通过：{failure['summary']}\n退出阶段：{cleanup_summary}"
        )
        self._log(
            "hold_failure_cleanup",
            state["summary"],
            outcome=state["status"],
            exit_completed=state["exit_completed"],
        )

    async def _run_item_inner(self, item, index):
        state = self.results[item.id]
        state["attempts"] += 1
        state["steps"] = 0
        state["status"] = "running"
        state["last_error"] = ""
        self.message = (
            f"正在执行第 {index + 1} 项：{item.title or item.task.splitlines()[0]}"
        )
        self._log("item_start", self.message)
        self._last_motion = None
        if item.screen_off_after_seconds or item.wake_before_start:
            if self.plan.observe_only:
                raise ScreenError("仅观察模式不能执行屏幕动作。")
            await self._checkpoint()
            if self._screen is None:
                self._screen = await ScreenDevice.connect()
            if item.wake_before_start and not state["enter_completed"]:
                state["phase"] = "wake"
                await self.status_reader(str(self.base_url), observe_only=False)
                state["screen_wake"] = await self._screen.wake(
                    str(self.base_url), self._checkpoint, self._screen_log
                )
                self._save()
        if (
            state["enter_completed"]
            and not state["hold_completed"]
            and item.hold_seconds
            and not item.screen_off_after_seconds
        ):
            criteria = item.hold_criteria or item.success_criteria
            if criteria and not await self._phase(
                item,
                index,
                "resume_check",
                "确认中断前的目标状态现在是否仍成立；有变化时在剩余预算内恢复，接着完成本项。\n"
                + "\n".join(criteria),
                criteria,
                readonly=self.plan.observe_only,
            ):
                return
        if not state["enter_completed"]:
            if not await self._phase(
                item,
                index,
                "enter",
                self._task_text(item, index),
                item.success_criteria,
            ):
                return
            state["enter_completed"] = True
            if item.screen_off_after_seconds and self._last_motion is not None:
                # Count final model/verification latency as idle time since the
                # last gesture receipt. Never count time the operator paused.
                state["hold_elapsed_seconds"] = min(
                    item.screen_off_after_seconds,
                    max(0.0, self._active_clock() - self._last_motion),
                )
            self._save()
        if item.hold_seconds and not state["hold_completed"]:
            if not await self._hold(item, index):
                await self._exit_after_failed_hold(item, index)
                return
        if item.exit_task.strip() and not state["exit_completed"]:
            if not await self._phase(
                item,
                index,
                "exit",
                "当前只执行本项退出阶段；先根据最新画面确认状态。\n" + item.exit_task,
                item.exit_criteria,
            ):
                return
            state["exit_completed"] = True
        state["status"] = "completed"
        state["phase"] = "completed"
        stage_verdicts = [
            phase.get("verification", {}).get("status", "claimed")
            for phase in state["phase_history"]
            if phase.get("status") == "completed"
        ]
        state["verification"] = {
            "status": "unknown"
            if item.hold_seconds and not (item.hold_criteria or item.screen_off_after_seconds)
            else "verified"
            if stage_verdicts and all(value == "verified" for value in stage_verdicts)
            else "claimed",
            "stages": stage_verdicts,
            "hold": "sleep_checked_at_intervals" if item.screen_off_after_seconds
            else "checked_at_intervals"
            if item.hold_seconds and item.hold_criteria
            else "timed_only_unverified"
            if item.hold_seconds
            else "not_requested",
            "notice": "任务完成与检查结论分别记录；间隔检查不证明两次观察之间始终符合条件。",
        }
        self._log("item_end", state["summary"], outcome="completed")

    def _interrupt_item(self, outcome, message):
        state = self.results.get(self.current)
        if state is None or state["status"] != "running":
            return
        state.update(status=outcome, last_error=message)
        if self.current in self.shared_state:
            self.shared_state[self.current]["result_status"] = outcome
        if state["phase_history"] and state["phase_history"][-1]["status"] == "running":
            state["phase_history"][-1].update(
                status=outcome, ended_at=time.time(), error=message
            )
        self._log("phase_end", message, outcome=outcome)
        self._log("item_end", message, outcome=outcome)

    async def _run(self, stack: ExitStack) -> None:
        assert self.control is not None
        try:
            indexed = {
                item.id: (index, item) for index, item in enumerate(self.plan.items)
            }
            for ident in self.order:
                index, item = indexed[ident]
                state = self.results.setdefault(item.id, blank_result())
                if not item.enabled or state["status"] != "pending":
                    continue
                await self._checkpoint()
                self.current = item.id
                failed_dependencies = [
                    dependency
                    for dependency in item.depends_on
                    if self.results.get(dependency, {}).get("status") != "completed"
                ]
                if failed_dependencies:
                    state.update(
                        status="blocked",
                        last_error="依赖项未完成",
                        summary="依赖项未完成；尚未操作此项。",
                    )
                else:
                    await self._run_item(item, index)
                if state["status"] != "completed":
                    self._log(
                        "item_end",
                        state["last_error"] or state["summary"],
                        outcome=state["status"],
                    )
                if self.control.stopped:
                    self.status = "stopped"
                    self.message = (
                        "本轮达到时间上限，未开始项保留；已发出的动作回执已保存。"
                        if self.timing.get("stop_reason") == "overall_time_limit"
                        else "清单已停止，未发送后续动作。"
                    )
                    break
                if state["status"] != "completed" and self.plan.stop_on_failure:
                    self.status = "attention"
                    self.message = (
                        "本项未完成，后续任务尚未执行。可重试此项，或跳过后继续。"
                    )
                    break
            else:
                self.status = (
                    "completed"
                    if all(
                        not item.enabled
                        or self.results[item.id]["status"] in {"completed", "skipped"}
                        for item in self.plan.items
                    )
                    else "finished"
                )
                self.message = "清单已执行结束。"
                self.current = None
            self._log("queue_end", self.message)
        except StopRequested as error:
            self.status = "stopped"
            self.message = str(error) or "清单已停止，后续任务尚未执行。"
            self._interrupt_item("stopped", self.message)
            self._log("queue_end", self.message)
        except asyncio.CancelledError:
            self.status = "interrupted"
            self.message = "清单服务已退出，已发出的动作可能仍会完成；不会自动恢复。"
            self._interrupt_item("interrupted", self.message)
            self._save()
            raise
        except Exception as error:
            self.status = "attention"
            self.message = f"清单停止：{type(error).__name__}: {error}"
            self._interrupt_item("error", self.message)
            self._log("error", self.message)
        finally:
            if self._deadline_worker is not None:
                self._deadline_worker.cancel()
                await asyncio.gather(self._deadline_worker, return_exceptions=True)
                self._deadline_worker = None
            self.timing = self._timing_snapshot()
            self.timing["ended_at"] = time.time()
            if not self.timing.get("stop_reason"):
                self.timing["stop_reason"] = self.status
            self._run_started = None
            self.timing_history = (self.timing_history + [deepcopy(self.timing)])[-20:]
            stack.close()
            self._save()

    def export_observations(self) -> Path:
        if self.active:
            raise BoardBusy("请在清单停止后导出，避免输出不完整的观察记录。")
        if not self.run_id:
            raise ValueError("尚无可导出的实验记录。")
        return blind_export(
            self.logs,
            self.run_id,
            self.results,
            self.order or [item.id for item in self.plan.items],
        )

    def frame_path(self, ident: str, name: str) -> Path:
        if (
            ident not in self.results
            or Path(name).name != name
            or "\\" in name
            or Path(name).suffix not in {".jpg", ".png"}
        ):
            raise ValueError("找不到画面。")
        directory = self.results[ident].get("directory")
        if not directory:
            raise ValueError("此项尚无画面。")
        target = (Path(directory) / name).resolve()
        if not target.is_relative_to(self.logs.resolve()) or not target.is_file():
            raise ValueError("找不到画面。")
        return target

    async def close(self) -> None:
        if self.worker is None or self.worker.done():
            return
        if self.control is not None:
            self.control.stop()
        try:
            await asyncio.wait_for(asyncio.shield(self.worker), timeout=5)
        except TimeoutError:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
