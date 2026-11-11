"""Profile isolation and the calibration-only launch contract."""

import importlib

from typer.testing import CliRunner

from touchtrace.cli import app


def test_huawei_starts_separate_profile_without_agent(mocker):
    module = importlib.import_module("touchtrace.cli.huawei")
    call = mocker.patch.object(module.subprocess, "call", return_value=0)
    result = CliRunner().invoke(app, ["huawei", "--port", "9048"])
    assert result.exit_code == 0
    command = call.call_args.args[0]
    assert command[-5:] == ["server", "--replace", "--no-runtime", "--port", "9048"]
    assert call.call_args.kwargs["env"]["TOUCHTRACE_PHONE_PROFILE"] == "huawei"


def test_huawei_child_failure_is_reported(mocker):
    module = importlib.import_module("touchtrace.cli.huawei")
    mocker.patch.object(module.subprocess, "call", return_value=7)
    assert CliRunner().invoke(app, ["huawei"]).exit_code == 7
