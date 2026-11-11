"""Launching the UI does not launch a second hardware service or an agent run."""

import json

import httpx
import pytest
from typer.testing import CliRunner

from touchtrace.cli import app
from touchtrace.port.locks import FileLockBusy, exclusive_file_lock

PAGE = '<button id="startBtn"></button><textarea id="bulkText"></textarea>touchtrace-checklist-draft-v1'


def test_agent_ui_is_loopback_only_and_does_not_start_phone_tasks(mocker, tmp_path):
    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    build = mocker.patch("touchtrace.taskboard.server.build_app")
    server = mocker.patch("uvicorn.Server")
    task = mocker.patch("touchtrace.agent.huawei_task.run_task")

    def run():
        saved = json.loads((tmp_path / "huawei-agent-ui.json").read_text())
        assert saved == {"port": 8069}

    server.return_value.run.side_effect = run
    result = CliRunner().invoke(app, ["huawei-agent", "--port", "8069", "--no-open"])
    assert result.exit_code == 0, result.output
    assert "http://127.0.0.1:8069/" in result.output
    assert build.call_count == 1 and server.return_value.run.call_count == 1
    assert server.call_args.args[0].host == "127.0.0.1"
    assert not (tmp_path / "huawei-agent-ui.json").exists()
    task.assert_not_called()


@pytest.mark.parametrize("no_open", [False, True])
@pytest.mark.parametrize("saved_port", [None, 8069])
def test_repeated_launch_reuses_page_only(
    mocker, tmp_path, respx_mock, no_open, saved_port
):
    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    build = mocker.patch("touchtrace.taskboard.server.build_app")
    server = mocker.patch("uvicorn.Server")
    task = mocker.patch("touchtrace.agent.huawei_task.run_task")
    browser = mocker.patch("webbrowser.open")
    if saved_port:
        (tmp_path / "huawei-agent-ui.json").write_text(json.dumps({"port": saved_port}))
    url = f"http://127.0.0.1:{saved_port or 8059}/"
    page = respx_mock.get(url).mock(return_value=httpx.Response(200, text=PAGE))
    with exclusive_file_lock(tmp_path / "huawei-agent-ui.lock"):
        result = CliRunner().invoke(
            app, ["huawei-agent"] + (["--no-open"] if no_open else [])
        )
    assert result.exit_code == 0, result.output
    assert url in result.output and "批量粘贴" in result.output
    assert page.call_count == 1 and len(respx_mock.calls) == 1
    build.assert_not_called()
    server.assert_not_called()
    task.assert_not_called()
    if no_open:
        browser.assert_not_called()
    else:
        browser.assert_called_once_with(url)
    if saved_port:
        assert json.loads((tmp_path / "huawei-agent-ui.json").read_text()) == {
            "port": saved_port
        }


@pytest.mark.parametrize(
    "reply",
    [httpx.Response(200, text="another service"), httpx.ConnectError("unreachable")],
)
def test_held_lock_without_reachable_ui_does_not_open_an_unrelated_page(
    mocker, tmp_path, respx_mock, reply
):
    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    build = mocker.patch("touchtrace.taskboard.server.build_app")
    browser = mocker.patch("webbrowser.open")
    route = respx_mock.get("http://127.0.0.1:8059/")
    if isinstance(reply, Exception):
        route.mock(side_effect=reply)
    else:
        route.mock(return_value=reply)
    with exclusive_file_lock(tmp_path / "huawei-agent-ui.lock"):
        result = CliRunner().invoke(app, ["huawei-agent"])
    assert result.exit_code == 1
    assert "暂时未能连接页面" in result.output and "lock is held" not in result.output
    browser.assert_not_called()
    build.assert_not_called()


def test_unreadable_or_stale_port_record_falls_back_to_requested_port(
    mocker, tmp_path, respx_mock
):
    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    state_path = tmp_path / "huawei-agent-ui.json"
    url = "http://127.0.0.1:8059/"
    respx_mock.get(url).mock(return_value=httpx.Response(200, text=PAGE))
    respx_mock.get("http://127.0.0.1:8069/").mock(
        side_effect=httpx.ConnectError("stale")
    )
    with exclusive_file_lock(tmp_path / "huawei-agent-ui.lock"):
        for saved in ("broken", '{"port": 8069}', "[]", '{"port": true}'):
            state_path.write_text(saved)
            result = CliRunner().invoke(app, ["huawei-agent", "--no-open"])
            assert result.exit_code == 0, result.output
            assert url in result.output
            assert state_path.read_text() == saved


def test_isolated_state_uses_own_ui_lock_but_shared_phone_lock(mocker, tmp_path):
    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    build = mocker.patch("touchtrace.taskboard.server.build_app")
    server = mocker.patch("uvicorn.Server")
    task = mocker.patch("touchtrace.agent.huawei_task.run_task")
    isolated = tmp_path / "new instance"
    original = tmp_path / "huawei-agent-ui.json"
    original.write_text('{"port":8059}', encoding="utf-8")

    def run():
        board = build.call_args.args[0]
        assert board.directory == isolated.resolve()
        assert board.path == isolated / "checklist.json"
        assert board.lock_path == tmp_path / "huawei-task.lock"
        saved = json.loads((isolated / "ui.json").read_text())
        assert saved["port"] == 8060 and len(saved["instance"]) == 24
        with pytest.raises(FileLockBusy):
            with exclusive_file_lock(isolated / "ui.lock"):
                pass
        with exclusive_file_lock(tmp_path / "huawei-task.lock"):
            with pytest.raises(FileLockBusy):
                with exclusive_file_lock(board.lock_path):
                    pass

    server.return_value.run.side_effect = run
    with exclusive_file_lock(tmp_path / "huawei-agent-ui.lock"):
        result = CliRunner().invoke(
            app,
            [
                "huawei-agent",
                "--port",
                "8060",
                "--state-dir",
                str(isolated),
                "--no-open",
            ],
        )
    assert result.exit_code == 0, result.output
    assert original.read_text() == '{"port":8059}'
    assert not (isolated / "ui.json").exists()
    assert (isolated / "ui.lock").is_file()
    task.assert_not_called()


@pytest.mark.parametrize("matching_identity", [True, False])
def test_isolated_existing_instance_is_discovered_by_its_own_identity(
    mocker, tmp_path, respx_mock, matching_identity
):
    from touchtrace.cli.huawei_agent import _instance_identity

    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    build = mocker.patch("touchtrace.taskboard.server.build_app")
    server = mocker.patch("uvicorn.Server")
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    identity = _instance_identity(isolated)
    (isolated / "ui.json").write_text(json.dumps({"port": 8071, "instance": identity}))
    route = respx_mock.get("http://127.0.0.1:8071/").mock(
        return_value=httpx.Response(
            200,
            text=PAGE,
            headers={
                "x-touchtrace-instance": identity if matching_identity else "unrelated"
            },
        )
    )
    with exclusive_file_lock(isolated / "ui.lock"):
        result = CliRunner().invoke(
            app,
            [
                "huawei-agent",
                "--state-dir",
                str(isolated),
                "--port",
                "8060",
                "--no-open",
            ],
        )
    assert result.exit_code == (0 if matching_identity else 1), result.output
    assert len(respx_mock.calls) == route.call_count == 1
    build.assert_not_called()
    server.assert_not_called()


def test_isolated_held_lock_without_metadata_does_not_reuse_default_ui(
    mocker, tmp_path, respx_mock
):
    mocker.patch("touchtrace.common.paths.HOME", tmp_path)
    build = mocker.patch("touchtrace.taskboard.server.build_app")
    isolated = tmp_path / "isolated"
    with exclusive_file_lock(isolated / "ui.lock"):
        result = CliRunner().invoke(
            app, ["huawei-agent", "--state-dir", str(isolated), "--no-open"]
        )
    assert result.exit_code == 1
    assert not respx_mock.calls
    build.assert_not_called()


async def test_isolated_instance_header_preserves_page_and_does_not_expose_path():
    from touchtrace.cli.huawei_agent import _InstanceHeader

    async def inner(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [(b"content-type", b"text/html")],
            }
        )
        await send({"type": "http.response.body", "body": PAGE.encode()})

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_InstanceHeader(inner, "opaque-instance-id")),
        base_url="http://test",
    ) as client:
        response = await client.get("/")
    assert response.text == PAGE
    assert response.headers["x-touchtrace-instance"] == "opaque-instance-id"
    assert response.headers["content-type"] == "text/html"
