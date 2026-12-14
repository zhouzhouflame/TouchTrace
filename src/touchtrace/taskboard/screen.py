"""Opt-in HarmonyOS power transitions. A checklist never supplies shell commands."""

import asyncio
import re
import shutil
import subprocess

from touchtrace.agent.engine.mcp_tool import McpClient
from touchtrace.agent.huawei_task import wake_sequence_arguments
from touchtrace.common.verdict import action_text


class ScreenError(RuntimeError):
    """The screen transition cannot safely continue."""


def select_usb(text: str) -> str:
    matches = [
        parts[0]
        for line in text.splitlines()
        if len(parts := line.split()) >= 3 and parts[1:3] == ["USB", "Connected"]
    ]
    if len(matches) != 1 or not re.fullmatch(
        r"[A-Za-z0-9_][A-Za-z0-9_.-]*", matches[0]
    ):
        raise ScreenError("需要且仅能连接一台已授权的 USB 鸿蒙手机。")
    return matches[0]


def power_state(text: str) -> str:
    matches = re.findall(r"(?m)^[ \t]*Current State:[ \t]*(\w+)", text)
    if len(matches) != 1 or matches[0] not in {"AWAKE", "SLEEP"}:
        raise ScreenError("无法确认手机当前亮屏或熄屏状态。")
    return matches[0]


def focus_state(text: str) -> str:
    focus = re.findall(r"(?m)^[ \t]*Focus window:[ \t]*(\d+)\b", text)
    if len(focus) == 1:
        rows = [
            cols
            for line in text.splitlines()
            if len(cols := line.split()) >= 5
            and cols[3] == focus[0]
            and cols[1].isdigit()
            and cols[2].isdigit()
        ]
        if len(rows) == 1:
            name, _, _, _, typ = rows[0][:5]
            if name.startswith("SCBScreenLock"):
                return "locked"
            if typ in {"1", "2001"}:
                return "app" if typ == "1" else "home"
    raise ScreenError("无法确认手机前台窗口，已停止解锁。")


def run_hdc(*args: str) -> str:
    exe = shutil.which("hdc")
    if not exe:
        raise ScreenError("未找到 hdc，请检查本机鸿蒙工具。")
    try:
        result = subprocess.run(
            [exe, *args],
            capture_output=True,
            timeout=6,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ScreenError("HDC 不可用或读取超时。") from exc
    if result.returncode or re.search(
        r"(?im)^\s*\[(?:fail|error)\]", result.stdout + "\n" + result.stderr
    ):
        raise ScreenError("HDC 命令执行失败，请确认 USB 连接与授权。")
    return result.stdout


class ScreenDevice:
    """Pin the single connected USB target for the lifetime of this run."""

    def __init__(self, target: str):
        self.target = target

    @classmethod
    async def connect(cls):
        target = select_usb(await asyncio.to_thread(run_hdc, "list", "targets", "-v"))
        device = cls(target)
        await device.power()
        return device

    async def _shell(self, *command):
        return await asyncio.to_thread(run_hdc, "-t", self.target, "shell", *command)

    async def power(self):
        return power_state(
            await self._shell("hidumper", "-s", "PowerManagerService", "-a", "-s")
        )

    async def focus(self):
        return focus_state(
            await self._shell("hidumper", "-s", "WindowManagerService", "-a", "-a")
        )

    async def _expect(self, expected):
        # A phone may briefly report INACTIVE while changing power state.
        for _ in range(10):
            await asyncio.sleep(0.25)
            try:
                if await self.power() == expected:
                    return
            except ScreenError:
                continue
        raise ScreenError(f"未能确认屏幕已进入 {expected} 状态，已停止清单。")

    async def suspend(self, checkpoint):
        before = await self.power()
        if before != "SLEEP":
            await checkpoint()
            reply = await self._shell("power-shell", "suspend")
            if "SuspendDevice is called" not in reply:
                raise ScreenError("系统未确认熄屏请求。")
        await self._expect("SLEEP")
        return before

    async def wake(self, base_url, checkpoint, record):
        before = await self.power()
        if before == "SLEEP":
            await checkpoint()
            reply = await self._shell("power-shell", "wakeup")
            if "WakeupDevice is called" not in reply:
                raise ScreenError("系统未确认唤醒请求。")
            await self._expect("AWAKE")
        record("屏幕已亮，正在核对锁屏状态。", before=before, power="AWAKE")
        focus = await self.focus()
        swiped = False
        if focus == "locked":
            record("前台为锁屏，准备执行一次机械臂上滑。", focus=focus)
            await checkpoint()
            async with McpClient(base_url) as client:
                # Recheck immediately before touching. Do not swipe an unlocked app.
                await checkpoint()
                if await self.power() != "AWAKE":
                    raise ScreenError("滑动前手机再次熄屏，已停止。")
                focus = await self.focus()
                if focus == "locked":
                    await checkpoint()
                    stroke = wake_sequence_arguments()["actions"][1]["arg"]
                    blocks = await client.call_tool("swipe", stroke)
                    response = action_text(blocks)
                    if not response:
                        raise ScreenError("锁屏上滑没有成功回执，已停止。")
                    swiped = True
            focus = await self.focus()
        if focus not in {"app", "home"} or await self.power() != "AWAKE":
            raise ScreenError("未确认解锁，请人工处理锁屏。不会尝试密码或重复滑动。")
        record(
            "确认已解锁，可继续当前任务。", power="AWAKE", focus=focus, swiped=swiped
        )
        return {"before": before, "power": "AWAKE", "focus": focus, "swiped": swiped}
