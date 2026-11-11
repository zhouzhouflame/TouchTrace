"""Huawei profile must not reuse iPhone calibration or execute iOS recipes."""

from types import SimpleNamespace

import pytest

from touchtrace.common import paths
from touchtrace.core.bridge.handler import serve_bridge_page
from touchtrace.core.orchestration.orchestrator import TouchTrace
from touchtrace.core.server.hardware_setup import handle_setup_page


def test_huawei_calibration_has_separate_bundle_and_cache(monkeypatch):
    monkeypatch.delenv("TOUCHTRACE_PHONE_PROFILE", raising=False)
    ios = paths.calibration_bundle()
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    assert paths.calibration_bundle() == ios.parent / "huawei" / "bundle.json"
    assert paths.calibration_cache_dir() == ios.parent / "huawei" / "cache"


@pytest.mark.asyncio
@pytest.mark.parametrize("huawei", [False, True])
async def test_profile_pages_include_only_the_selected_extensions(monkeypatch, huawei):
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei" if huawei else "ios")
    desktop = await handle_setup_page(SimpleNamespace(url=SimpleNamespace(port=8048)))
    phone = await serve_bridge_page(None)
    html = bytes(desktop.body).decode()
    bridge = bytes(phone.body).decode()
    assert f"const HUAWEI = {str(huawei).lower()}" in html
    assert ("function huaweiViewport" in html) == huawei
    assert ("panel.id = 'huawei-upload'" in bridge) == huawei
    assert "__PHONE_PROFILE_SCRIPT__" not in html + bridge
    assert "__HUAWEI_PROFILE__" not in html


@pytest.mark.parametrize(
    "operation,args",
    [
        ("screenshot", ()),
        ("home_screen", ()),
        ("go_back", ()),
        ("force_quit", ()),
        ("unlock_phone", ()),
        ("_send_to_clipboard", ("test",)),
    ],
)
def test_huawei_rejects_ios_operations_before_hardware_motion(
    monkeypatch, mocker, operation, args
):
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    phone = TouchTrace()
    observed = mocker.patch.object(phone, "_observed")
    with pytest.raises(RuntimeError, match="not adapted for Huawei"):
        getattr(phone, operation)(*args)
    observed.assert_not_called()


def test_huawei_cannot_become_ready_without_round_trip_validation(monkeypatch, mocker):
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    phone = TouchTrace()
    park = mocker.patch.object(phone.rig, "park")
    assert phone.become_ready() is False
    assert not phone.rig.ready
    park.assert_not_called()


@pytest.mark.asyncio
async def test_recalibration_clears_huawei_verification_even_on_failure(monkeypatch):
    from touchtrace.core.calibration.handler import _run_locked_step

    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    rig = TouchTrace().rig
    rig.huawei_validated = True
    rig.mark_ready()

    def failed_measurement():
        raise RuntimeError("measurement failed")

    response = await _run_locked_step(rig, failed_measurement, park_on_failure=False)
    assert response.status_code == 500
    assert not rig.huawei_validated
    assert not rig.ready


@pytest.mark.asyncio
async def test_ready_http_route_rejects_unverified_huawei(monkeypatch):
    from touchtrace.core.server.watch import register

    class Routes:
        def __init__(self):
            self.handlers = {}

        def custom_route(self, path, **kwargs):
            def decorate(handler):
                self.handlers[path] = handler
                return handler

            return decorate

    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    routes = Routes()
    register(routes, TouchTrace())
    response = await routes.handlers["/api/ready"](None)
    assert response.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 6, 64])
async def test_huawei_mcp_accepts_model_chosen_batch_length(monkeypatch, mocker, count):
    from mcp.server.mcpserver import MCPServer

    from touchtrace.core.orchestration import GestureResult
    from touchtrace.core.server.tools import register

    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    phone = TouchTrace()
    execute = mocker.patch.object(
        phone, "sequence", return_value=GestureResult(text="batch ok")
    )
    server = MCPServer("huawei-batch-test")
    register(server, phone)
    tools = {tool.name: tool for tool in await server.list_tools()}
    actions_schema = tools["sequence"].input_schema["properties"]["actions"]
    assert "maxItems" not in actions_schema
    actions = [{"tool_name": "tap", "arg": [0.2, 0.2, 0.3, 0.3]} for _ in range(count)]

    await server.call_tool("sequence", {"actions": actions})

    execute.assert_called_once_with(actions)
