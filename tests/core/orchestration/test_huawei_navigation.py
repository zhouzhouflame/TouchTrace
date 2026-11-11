"""Navigation is usable only after an observed test and explicit confirmation."""

import math

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from touchtrace.core.orchestration import gestures
from touchtrace.core.orchestration.huawei import HuaweiPhone
from touchtrace.core.orchestration.orchestrator import TouchTrace
from touchtrace.core.server.tools import register


@pytest.fixture
def huawei(monkeypatch):
    monkeypatch.setenv("TOUCHTRACE_PHONE_PROFILE", "huawei")
    phone = TouchTrace()
    phone.rig.huawei_validated = True
    phone.rig.huawei_phone.configure(
        {
            **phone.rig.huawei_phone.settings,
            "navigation": "gestures",
            "screen_awake": True,
        }
    )
    return phone


def test_confirmation_enables_one_action_only(huawei):
    rig = huawei.rig
    phone = rig.huawei_phone
    token = phone.record_test("go_back", rig)
    with pytest.raises(RuntimeError, match="has not been verified"):
        phone.require_verified("go_back", rig)
    phone.confirm("go_back", token, rig)
    phone.require_verified("go_back", rig)
    with pytest.raises(RuntimeError, match="has not been verified"):
        phone.require_verified("home_screen", rig)
    assert phone.capabilities(rig)["verified"] == {
        "home_screen": False,
        "go_back": True,
        "recent_apps": False,
    }


def test_changing_geometry_or_settings_revokes_navigation(huawei):
    rig = huawei.rig
    phone = rig.huawei_phone
    token = phone.record_test("home_screen", rig)
    phone.confirm("home_screen", token, rig)
    rig.calibration.cam_rotation = 1
    with pytest.raises(RuntimeError, match="has not been verified"):
        phone.require_verified("home_screen", rig)
    token = phone.record_test("home_screen", rig)
    phone.configure({**phone.settings, "back_side": "right"})
    with pytest.raises(ValueError, match="before confirming"):
        phone.confirm("home_screen", token, rig)


def test_unmark_ready_revokes_pending_and_confirmed_tests(huawei):
    rig = huawei.rig
    phone = rig.huawei_phone
    token = phone.record_test("home_screen", rig)
    phone.confirm("home_screen", token, rig)
    pending = phone.record_test("go_back", rig)
    rig.unmark_ready()
    assert not any(phone.capabilities(rig)["verified"].values())
    with pytest.raises(ValueError):
        phone.confirm("go_back", pending, rig)


def test_confirmation_expires_and_cannot_be_replayed(huawei, mocker):
    phone, rig = huawei.rig.huawei_phone, huawei.rig
    mocker.patch("touchtrace.core.orchestration.huawei.time.monotonic", return_value=0)
    token = phone.record_test("go_back", rig)
    mocker.patch("touchtrace.core.orchestration.huawei.time.monotonic", return_value=301)
    with pytest.raises(ValueError, match="window changed"):
        phone.confirm("go_back", token, rig)
    with pytest.raises(ValueError, match="before confirming"):
        phone.confirm("go_back", token, rig)


@pytest.mark.parametrize("invalid", [True, math.nan, math.inf, -0.1, 1.1, "0.5"])
def test_malformed_coordinates_are_rejected(huawei, invalid):
    settings = {**huawei.rig.huawei_phone.settings, "back_x": invalid}
    with pytest.raises(ValueError, match="back_x"):
        HuaweiPhone.validate(settings)


def test_button_mode_uses_configured_button_and_holds_recent_gesture(huawei):
    phone = huawei.rig.huawei_phone
    assert phone.recipe("recent_apps")[0].end_dwell > 0
    phone.configure({**phone.settings, "navigation": "buttons", "back_x": 0.8})
    recipe = phone.recipe("go_back")
    assert isinstance(recipe[0], gestures.Tap)
    assert sum(recipe[0].bbox[::2]) / 2 == pytest.approx(0.8)


def test_unverified_navigation_does_not_start_observation_or_motion(huawei, mocker):
    observed = mocker.patch.object(huawei, "_observed")
    with pytest.raises(RuntimeError, match="has not been verified"):
        huawei.home_screen()
    observed.assert_not_called()


def test_verified_navigation_executes_huawei_recipe(huawei, mocker):
    phone, rig = huawei.rig.huawei_phone, huawei.rig
    token = phone.record_test("go_back", rig)
    phone.confirm("go_back", token, rig)
    execute = mocker.patch.object(huawei, "_execute")
    mocker.patch.object(huawei, "_observed", side_effect=lambda act: act())
    assert huawei.go_back() == "Huawei navigation: go_back"
    execute.assert_called_once_with(phone.recipe("go_back")[0])


@pytest.mark.asyncio
async def test_model_inventory_hides_unavailable_ios_tools(huawei):
    server = MCPServer("huawei-test")
    register(server, huawei)
    tools = {tool.name: tool for tool in await server.list_tools()}
    assert {
        "phone_capabilities",
        "home_screen",
        "go_back",
        "recent_apps",
        "peek",
    } <= tools.keys()
    assert (
        not {"screenshot", "send_to_clipboard", "unlock_phone", "force_quit"}
        & tools.keys()
    )
    assert "iPhone" not in tools["home_screen"].description
    assert "send_to_clipboard" not in str(tools["sequence"].input_schema)
    with pytest.raises(ToolError, match="has not been verified"):
        await server.call_tool("home_screen", {})


def test_huawei_batch_rejects_clipboard_before_any_motion(huawei, mocker):
    observed = mocker.patch.object(huawei, "_observed")
    with pytest.raises(ValueError, match="no clipboard"):
        huawei.sequence([
            {"tool_name": "tap", "arg": [.2, .2, .3, .3]},
            {"tool_name": "send_to_clipboard", "arg": "test"},
        ])
    observed.assert_not_called()


def test_static_model_inventory_matches_huawei_profile(huawei):
    from touchtrace.agent.engine.mcp_inventory import discover_mcp_tools

    inventory = {tool["name"]: tool["description"] for tool in discover_mcp_tools()}
    assert "phone_capabilities" in inventory and "recent_apps" in inventory
    assert "screenshot" not in inventory
    assert "iPhone" not in inventory["go_back"]
