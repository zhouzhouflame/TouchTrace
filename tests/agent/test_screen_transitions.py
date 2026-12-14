"""Clock, recovery and lock-screen tests with no device or vendor API."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from touchtrace.taskboard import screen
from touchtrace.taskboard.model import Checklist
from touchtrace.taskboard.runner import ChecklistRunner


def build_plan(**changes):
    first = dict(
        id="route", task="view map", hold_seconds=80, screen_off_after_seconds=10
    )
    first.update(changes)
    second = dict(id="verify", task="confirm", wake_before_start=True)
    return Checklist(items=[first, second], stop_on_failure=False)


@pytest.mark.parametrize(
    "changes",
    [
        {"screen_off_after_seconds": 80},
        {"screen_off_after_seconds": -1},
        {"screen_off_after_seconds": True},
        {"wake_before_start": 1},
        {"hold_criteria": ["keep scrolling"]},
        {"exit_task": "return home"},
    ],
)
def test_bad_schedules_rejected(changes):
    with pytest.raises(ValidationError):
        build_plan(**changes)


@pytest.mark.parametrize("field", ["shuffle", "observe_only"])
def test_no_unordered_or_readonly_power_action(field):
    plan = build_plan().model_dump()
    plan[field] = True
    with pytest.raises(ValidationError):
        Checklist.model_validate(plan)


class Clock:
    now = 0.0

    async def sleep(self, s):
        self.now += s
        await asyncio.sleep(0)


def make_test(tmp_path, monkeypatch):
    clock = Clock()
    events = []
    device = SimpleNamespace()

    async def suspend(checkpoint):
        await checkpoint()
        events.append(("suspend", clock.now))
        return "AWAKE"

    async def wake(base, checkpoint, record):
        await checkpoint()
        events.append(("wake", clock.now))
        return {"swiped": True, "power": "AWAKE", "focus": "app"}

    device.suspend = AsyncMock(side_effect=suspend)
    device.wake = AsyncMock(side_effect=wake)
    device.power = AsyncMock(return_value="SLEEP")
    connect = AsyncMock(return_value=device)
    monkeypatch.setattr(screen.ScreenDevice, "connect", connect)

    async def run(task, model, base, **kw):
        key = kw["run_context"]["item_id"]
        events.append((key, clock.now))
        if key == "route":
            kw["on_event"](
                {"event": "tool_end", "tool": "swipe", "text": "test", "step": 1}
            )
            clock.now += 3
        return SimpleNamespace(
            status="completed",
            steps=1,
            summary="test",
            memory={},
            metrics={},
            verification={"status": "verified"},
        )

    runner = ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        task_runner=run,
        model="openai/mock",
        base_url="http://127.0.0.1:1",
        status_reader=AsyncMock(return_value={}),
        monotonic=lambda: clock.now,
        sleep=clock.sleep,
    )
    runner.lock_path = tmp_path / "rig.lock"
    runner.update(build_plan())
    runner._save = lambda: None
    return runner, clock, events, device, connect


async def finish(runner):
    await runner.start()
    await asyncio.wait_for(runner.worker, 5)


@pytest.mark.asyncio
async def test_motion_receipt_sets_timer_no_double_counting(tmp_path, monkeypatch):
    runner, clock, events, dev, _ = make_test(tmp_path, monkeypatch)
    await finish(runner)
    assert runner.status == "completed"
    assert events == [("route", 0), ("suspend", 10), ("wake", 80), ("verify", 80)]
    assert runner.results["route"]["screen_off"]["checks"] == 4
    assert runner.results["verify"]["screen_wake"]["swiped"]
    assert dev.suspend.await_count == 1


@pytest.mark.asyncio
async def test_power_failure_stops_even_when_continue_is_allowed(tmp_path, monkeypatch):
    runner, _, _, dev, _ = make_test(tmp_path, monkeypatch)
    dev.power.return_value = "AWAKE"
    await finish(runner)
    assert runner.status == "attention"
    assert runner.results["route"]["status"] == "error"
    dev.wake.assert_not_awaited()
    assert runner.results["verify"]["status"] == "pending"


@pytest.mark.asyncio
async def test_pause_excluded_and_stop_does_not_send_more_actions(
    tmp_path, monkeypatch
):
    runner, clock, events, dev, _ = make_test(tmp_path, monkeypatch)
    await runner.start()
    while clock.now < 6 and not runner.worker.done():
        await asyncio.sleep(0)
    runner.pause()
    await asyncio.sleep(0)
    assert runner.status == "paused"
    clock.now += 150
    dev.suspend.assert_not_awaited()
    runner.resume()
    while not dev.suspend.await_count and not runner.worker.done():
        await asyncio.sleep(0)
    runner.stop()
    await asyncio.wait_for(runner.worker, 5)
    dev.wake.assert_not_awaited()
    assert events == [("route", 0), ("suspend", 160)]
    assert runner.results["route"]["status"] == "stopped"
    runner.change_item("route", "retry")
    await finish(runner)
    assert runner.status == "completed"
    assert dev.suspend.await_count == 1
    assert events[2:] == [("wake", 230), ("verify", 230)]


@pytest.mark.asyncio
async def test_existing_plans_need_no_hdc(tmp_path, monkeypatch):
    runner, _, events, _, connect = make_test(tmp_path, monkeypatch)
    runner.update(Checklist(items=[dict(id="check", task="observe", hold_seconds=1)]))
    await finish(runner)
    connect.assert_not_awaited()
    assert events == [("check", 0)]


@pytest.mark.asyncio
async def test_sleep_already_off_does_not_toggle_or_claim_command():
    dev = screen.ScreenDevice("test")
    dev.power = AsyncMock(return_value="SLEEP")
    dev._expect = AsyncMock()
    dev._shell = AsyncMock()
    assert await dev.suspend(AsyncMock()) == "SLEEP"
    dev._shell.assert_not_awaited()
    dev._expect.assert_awaited_once_with("SLEEP")


@pytest.mark.asyncio
@pytest.mark.parametrize("focus", ["home", "app"])
async def test_no_swipe_on_unlocked_screen(focus, monkeypatch):
    dev = screen.ScreenDevice("test")
    dev.power = AsyncMock(return_value="AWAKE")
    dev.focus = AsyncMock(return_value=focus)
    dev._shell = AsyncMock()
    client = MagicMock()
    monkeypatch.setattr(screen, "McpClient", client)
    result = await dev.wake("local", AsyncMock(), MagicMock())
    assert result["swiped"] is False
    client.assert_not_called()
    dev._shell.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("after", ["locked", "app"])
async def test_unlock_one_stroke_never_tries_credentials(after, monkeypatch):
    dev = screen.ScreenDevice("test")
    dev.power = AsyncMock(side_effect=["SLEEP", "AWAKE", "AWAKE"])
    dev.focus = AsyncMock(side_effect=["locked", "locked", after])
    dev._shell = AsyncMock(return_value="WakeupDevice is called")
    dev._expect = AsyncMock()
    mcp = MagicMock()
    client = mcp.return_value.__aenter__.return_value
    client.call_tool = AsyncMock(return_value=[{"type": "text", "text": "Swiped up"}])
    monkeypatch.setattr(screen, "McpClient", mcp)
    if after == "locked":
        with pytest.raises(screen.ScreenError, match="人工"):
            await dev.wake("local", AsyncMock(), MagicMock())
    else:
        result = await dev.wake("local", AsyncMock(), MagicMock())
        assert result["focus"] == "app" and result["swiped"]
    dev._shell.assert_awaited_once_with("power-shell", "wakeup")
    client.call_tool.assert_awaited_once()
    assert client.call_tool.call_args.args[0] == "swipe"
    assert client.call_tool.call_args.args[1]["direction"] == "up"


@pytest.mark.asyncio
@pytest.mark.parametrize("wrong_reply", [True, False])
async def test_no_false_sleep_success(monkeypatch, wrong_reply):
    dev = screen.ScreenDevice("test")
    dev.power = AsyncMock(return_value="AWAKE")
    dev._shell = AsyncMock(
        return_value="unknown" if wrong_reply else "SuspendDevice is called"
    )
    monkeypatch.setattr(screen.asyncio, "sleep", AsyncMock())
    with pytest.raises(screen.ScreenError):
        await dev.suspend(AsyncMock())
    dev._shell.assert_awaited_once_with("power-shell", "suspend")


@pytest.mark.asyncio
async def test_suspend_tolerates_transitional_state_but_requires_sleep(monkeypatch):
    dev = screen.ScreenDevice("test")
    dev.power = AsyncMock(
        side_effect=["AWAKE", screen.ScreenError("INACTIVE"), "SLEEP"]
    )
    dev._shell = AsyncMock(return_value="SuspendDevice is called")
    monkeypatch.setattr(screen.asyncio, "sleep", AsyncMock())
    assert await dev.suspend(AsyncMock()) == "AWAKE"
    dev._shell.assert_awaited_once_with("power-shell", "suspend")
    assert dev.power.await_count == 3


@pytest.mark.asyncio
async def test_rig_connection_race_does_not_swipe_app(monkeypatch):
    dev = screen.ScreenDevice("test")
    dev.power = AsyncMock(return_value="AWAKE")
    dev.focus = AsyncMock(side_effect=["locked", "app", "app"])
    dev._shell = AsyncMock()
    mcp = MagicMock()
    mcp.return_value.__aenter__.return_value.call_tool = AsyncMock()
    monkeypatch.setattr(screen, "McpClient", mcp)
    outcome = await dev.wake("local", AsyncMock(), MagicMock())
    assert outcome["swiped"] is False
    dev._shell.assert_not_awaited()
    mcp.return_value.__aenter__.return_value.call_tool.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_wake_prevents_following_model_call(tmp_path, monkeypatch):
    runner, _, events, dev, _ = make_test(tmp_path, monkeypatch)
    dev.wake.side_effect = screen.ScreenError("人工解锁")
    await finish(runner)
    assert events == [("route", 0), ("suspend", 10)]
    assert runner.status == "attention"
    assert runner.results["verify"]["status"] == "error"
    assert "人工解锁" in runner.message
