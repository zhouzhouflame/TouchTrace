"""Interactive tasks share context only until the operator starts a new round."""

import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock

import httpx
import pytest

from touchtrace.agent.huawei_task import TaskReport
from touchtrace.port.locks import FileLockBusy, exclusive_file_lock
from touchtrace.taskboard.chat import InstructionChat
from touchtrace.taskboard.runner import BoardBusy, ChecklistRunner
from touchtrace.taskboard.server import build_app


@pytest.fixture
def board(tmp_path):
    board = ChecklistRunner(
        tmp_path / "state",
        tmp_path / "logs",
        base_url="http://localhost:9048",
        model="test/model",
        status_reader=AsyncMock(return_value={"ready": True}),
    )
    board.lock_path = tmp_path / "phone.lock"
    return board


async def test_context_round_reset_and_output(board):
    contexts = []

    async def execute(task, model, base, **kwargs):
        contexts.append(deepcopy(kwargs["shared_state"]))
        kwargs["emit"]("[1/20] tap {}")
        kwargs["on_event"]({"event": "tool_end", "text": "tap completed"})
        return TaskReport(
            "completed",
            "video paused",
            1,
            kwargs["directory"],
            memory={"current_state": "player", "facts": ["video title"]},
        )

    board.task_runner = execute
    chat = InstructionChat(board)
    await chat.start("Open video")
    await chat.worker
    await chat.start("Continue playing", 30)
    await chat.worker
    assert contexts[0] == {"conversation": []}
    assert contexts[1]["conversation"][0]["instruction"] == "Open video"
    assert contexts[1]["conversation"][0]["current_state"] == "player"
    assert any(e["text"] == "tap completed" for e in chat.events)
    assert chat.turns[-1]["max_steps"] == 30
    old_round = chat.round_id
    chat.new_round()
    assert chat.round_id != old_round and not chat.events and not chat.turns
    await chat.start("Open settings")
    await chat.worker
    assert contexts[2] == {"conversation": []}


async def test_stop_and_phone_lock(board):
    entered = asyncio.Event()
    proceed = asyncio.Event()

    async def execute(task, model, base, **kwargs):
        entered.set()
        await proceed.wait()
        from touchtrace.agent.task_control import StopRequested

        with pytest.raises(StopRequested):
            await kwargs["checkpoint"]()
        return TaskReport("stopped", "stopped", 1, kwargs["directory"])

    board.task_runner = execute
    chat = InstructionChat(board)
    await chat.start("Open video")
    await entered.wait()
    with pytest.raises(FileLockBusy), exclusive_file_lock(board.lock_path):
        pass
    with pytest.raises(BoardBusy):
        chat.new_round()
    with pytest.raises(BoardBusy):
        await chat.start("Another task")
    chat.stop()
    assert chat.status == "stopping"
    proceed.set()
    await chat.worker
    assert chat.status == "stopped"
    with exclusive_file_lock(board.lock_path):
        pass


async def test_readiness_failure_releases_lock_and_no_task(board):
    board.status_reader.side_effect = RuntimeError("hardware offline")
    board.task_runner = AsyncMock()
    chat = InstructionChat(board)
    with pytest.raises(RuntimeError, match="offline"):
        await chat.start("Open video")
    assert not chat.active and not chat.turns
    board.task_runner.assert_not_called()
    with exclusive_file_lock(board.lock_path):
        pass


async def test_chat_routes_offline_validation_and_checklist_isolation(board):
    board.task_runner = AsyncMock()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=build_app(board)),
        base_url="http://127.0.0.1:8059",
    ) as client:
        page = await client.get("/")
        assert 'id="instructionWorkspace"' in page.text
        assert (await client.get("/instruction-chat.js")).status_code == 200
        assert (await client.get("/api/chat")).json()["turns"] == []
        assert (
            await client.post("/api/chat", json={"action": "send", "task": ""})
        ).status_code == 400
        assert (
            await client.post(
                "/api/chat", json={"action": "send", "task": "test", "max_steps": True}
            )
        ).status_code == 400
        board.status = "running"
        assert (
            await client.post("/api/chat", json={"action": "send", "task": "test"})
        ).status_code == 409
        board.status = "idle"
        assert (
            await client.post("/api/chat", json={"action": "new_round"})
        ).status_code == 200
        assert not board.plan.items
    board.task_runner.assert_not_called()
