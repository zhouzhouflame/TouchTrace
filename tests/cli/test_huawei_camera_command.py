"""Camera adjustment reuses the live service and does not restart the rig."""

from types import SimpleNamespace

from typer.testing import CliRunner

from touchtrace.cli import app


def test_camera_opens_only_the_short_flow(mocker):
    mocker.patch(
        "touchtrace.common.runtime_state.read_live",
        return_value={"host": "127.0.0.1", "port": 9048},
    )
    mocker.patch(
        "touchtrace.cli.huawei_camera.httpx.get",
        return_value=SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {
                "camera": True,
                "camera_index": 2,
                "phone_capabilities": {"profile": "huawei"},
            },
        ),
    )
    browser = mocker.patch("touchtrace.cli.huawei_camera.webbrowser.open")
    result = CliRunner().invoke(app, ["huawei-camera"])
    assert result.exit_code == 0, result.output
    browser.assert_called_once_with(
        "http://127.0.0.1:9048/setup-huawei?camera=1&camera_index=2"
    )


def test_camera_refuses_missing_service_without_starting_hardware(mocker):
    mocker.patch("touchtrace.common.runtime_state.read_live", return_value=None)
    browser = mocker.patch("touchtrace.cli.huawei_camera.webbrowser.open")
    result = CliRunner().invoke(app, ["huawei-camera"])
    assert result.exit_code == 1
    browser.assert_not_called()


def test_camera_can_override_index_and_handles_browser_failure(mocker):
    import webbrowser

    mocker.patch(
        "touchtrace.common.runtime_state.read_live",
        return_value={"host": "127.0.0.1", "port": 8048},
    )
    mocker.patch(
        "touchtrace.cli.huawei_camera.httpx.get",
        return_value=SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"camera": True, "phone_capabilities": {"profile": "huawei"}},
        ),
    )
    mocker.patch(
        "touchtrace.cli.huawei_camera.webbrowser.open", side_effect=webbrowser.Error()
    )
    result = CliRunner().invoke(app, ["huawei-camera", "--camera-index", "3"])
    assert result.exit_code == 0
    assert "camera=1&camera_index=3" in result.output
