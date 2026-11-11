"""Interactive instructions over the same task executor and phone lock."""

import asyncio
import json
import time
import uuid
from contextlib import ExitStack
from copy import deepcopy

from touchtrace.agent.task_control import TaskControl
from touchtrace.port.locks import exclusive_file_lock
from touchtrace.taskboard.runner import BoardBusy


class InstructionChat:
    def __init__(self, board):
        self.board = board
        self.worker = None
        self.control = None
        self.new_round()

    @property
    def active(self):
        return self.status in {"starting", "running", "stopping"}

    def new_round(self):
        if self.worker is not None and not self.worker.done():
            raise BoardBusy("请先停止当前指令，等待执行结束后再开始新一轮。")
        self.round_id = uuid.uuid4().hex[:12]
        self.status = "idle"
        self.turns = []
        self.context = []
        self.events = []
        self.sequence = 0

    def log(self, kind, text):
        self.sequence += 1
        self.events.append(
            {"id": self.sequence, "kind": kind, "text": str(text), "time": time.time()}
        )
        self.events = self.events[-400:]

    def snapshot(self):
        return deepcopy(
            {
                "round_id": self.round_id,
                "status": self.status,
                "active": self.active,
                "turns": self.turns,
                "events": self.events,
                "sequence": self.sequence,
            }
        )

    async def start(self, task, max_steps=20):
        if self.active or self.board.active:
            raise BoardBusy("手机正在执行任务，请等待结束或先停止。")
        if not isinstance(task, str) or not task.strip() or len(task) > 12000:
            raise ValueError("请输入 1～12000 字的指令。")
        if type(max_steps) is not int or not 1 <= max_steps <= 100:
            raise ValueError("步数需为 1～100 的整数。")
        self.status = "starting"
        self.control = TaskControl()
        stack = ExitStack()
        try:
            # Acquire before awaiting so concurrent starts cannot race.
            stack.enter_context(exclusive_file_lock(self.board.lock_path))
            base, model = self.board.resolve_connection()
            await self.board.status_reader(base)
            if self.control.stopped:
                self.status = "stopped"
                stack.close()
                return
            turn = {
                "task": task.strip(),
                "status": "running",
                "summary": "",
                "steps": 0,
                "directory": None,
                "max_steps": max_steps,
            }
            self.turns.append(turn)
            self.log("user", turn["task"])
            self.status = "running"
            self.worker = asyncio.create_task(self._run(turn, base, model, stack))
        except BaseException:
            stack.close()
            self.status = "idle"
            raise

    async def _run(self, turn, base, model, stack):
        directory = (
            self.board.logs.parent
            / "huawei-chat"
            / self.round_id
            / f"turn-{len(self.turns):03d}"
        )
        try:

            def observe(event):
                if event.get("event") == "tool_end" and event.get("text"):
                    self.log("tool", event["text"])

            report = await self.board.task_runner(
                turn["task"],
                model,
                base,
                max_steps=turn["max_steps"],
                directory=directory,
                emit=lambda text: self.log("process", text),
                checkpoint=self.control.checkpoint,
                on_event=observe,
                shared_state={"conversation": deepcopy(self.context)},
                run_context={
                    "mode": "interactive",
                    "round": self.round_id,
                    "turn": len(self.turns),
                },
            )
            turn.update(
                status=report.status,
                summary=report.summary,
                steps=report.steps,
                directory=str(report.directory),
            )
            self.context.append(
                {
                    "instruction": turn["task"],
                    "status": report.status,
                    "result": report.summary,
                    "current_state": report.memory.get("current_state", ""),
                    "facts": report.memory.get("facts", []),
                }
            )
            # Carry summaries between instructions; keep the runner's context bound.
            while (
                len(json.dumps({"conversation": self.context}, ensure_ascii=False))
                > 22000
            ):
                self.context.pop(0)
            self.log(
                "result",
                f"{report.status} · {report.summary}\n执行步数：{report.steps}\n记录：{report.directory}",
            )
            self.status = report.status
        except asyncio.CancelledError:
            turn.update(status="stopped", summary="服务已停止。")
            self.status = "stopped"
            raise
        except Exception as error:
            turn.update(
                status="error",
                summary=f"{type(error).__name__}: {error}",
                directory=str(directory),
            )
            self.status = "error"
            self.log("error", turn["summary"])
        finally:
            stack.close()

    def stop(self):
        if self.active and self.control:
            self.control.stop()
            self.status = "stopping"

    async def close(self):
        self.stop()
        if self.worker and not self.worker.done():
            try:
                await asyncio.wait_for(asyncio.shield(self.worker), timeout=5)
            except TimeoutError:
                self.worker.cancel()
                await asyncio.gather(self.worker, return_exceptions=True)
