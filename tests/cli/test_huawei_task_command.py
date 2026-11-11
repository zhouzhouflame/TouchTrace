"""The task command drives the live service and never restarts calibration."""

from unittest.mock import AsyncMock

from typer.testing import CliRunner

from touchtrace.agent.huawei_task import TaskReport
from touchtrace.cli import app


def test_task_uses_current_model_and_live_port(mocker, tmp_path):
    mocker.patch("touchtrace.common.runtime_state.read_live", return_value={"host": "0.0.0.0", "port": 9048})
    mocker.patch("touchtrace.common.config.model_ref_with_source", return_value=("qwen/test-model", "config"))
    run = mocker.patch("touchtrace.agent.huawei_task.run_task", new=AsyncMock(return_value=TaskReport("completed", "Observed", 0, tmp_path)))
    result = CliRunner().invoke(app, ["huawei-task", "Describe the screen", "--observe-only", "--max-steps", "3"])
    assert result.exit_code == 0, result.output
    assert run.call_args.args == ("Describe the screen", "qwen/test-model", "http://127.0.0.1:9048")
    assert run.call_args.kwargs["max_steps"] == 3
    assert run.call_args.kwargs["observe_only"] is True


def test_task_does_not_start_a_server_when_none_is_live(mocker):
    mocker.patch("touchtrace.common.runtime_state.read_live", return_value=None)
    run = mocker.patch("touchtrace.agent.huawei_task.run_task", new=AsyncMock())
    result = CliRunner().invoke(app, ["huawei-task", "Open Settings"])
    assert result.exit_code == 1
    assert "finish its calibration" in result.output
    run.assert_not_called()


def test_model_reported_failure_is_nonzero(mocker, tmp_path):
    mocker.patch("touchtrace.common.runtime_state.read_live", return_value={"host": "127.0.0.1", "port": 8048})
    mocker.patch("touchtrace.common.config.model_ref_with_source", return_value=("qwen/test-model", "config"))
    mocker.patch("touchtrace.agent.huawei_task.run_task", new=AsyncMock(return_value=TaskReport("blocked", "Target missing", 2, tmp_path)))
    result = CliRunner().invoke(app, ["huawei-task", "Open Settings"])
    assert result.exit_code == 1
    assert "Target missing" in result.output
