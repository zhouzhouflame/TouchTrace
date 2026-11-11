import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager

import pytest

from touchtrace.common import runtime_state, server_control
from touchtrace.port.locks import FileLockBusy


@pytest.fixture
def state_path(tmp_path, monkeypatch):
    path = tmp_path / "server.json"
    monkeypatch.setattr(server_control.paths, "runtime_state_file", lambda: path)
    return path


def test_shutdown_request_targets_exact_instance(state_path):
    runtime_state.write("127.0.0.1", 8048, no_runtime=True)
    old = json.loads(state_path.read_text())
    server_control.request_stop(old)
    assert server_control.shutdown_requested()
    runtime_state.write("127.0.0.1", 8048, no_runtime=True)
    assert not server_control.shutdown_requested()


def test_other_pid_shutdown_request_ignored(state_path):
    runtime_state.write("127.0.0.1", 8048, no_runtime=True)
    state = json.loads(state_path.read_text())
    state["pid"] = os.getpid() + 1
    server_control.request_stop(state)
    assert not server_control.shutdown_requested()


def test_malformed_request_ignored(state_path):
    runtime_state.write("127.0.0.1", 8048, no_runtime=True)
    state_path.with_suffix(".shutdown.json").write_text("null")
    assert not server_control.shutdown_requested()


def test_replace_waits_for_old_lock_and_requests_stop_once(state_path, mocker):
    attempts = []

    @contextmanager
    def lock(path):
        attempts.append(path)
        if len(attempts) < 3:
            raise FileLockBusy("held")
        yield

    state = {"pid": os.getpid() + 1, "started_at": 1, "shutdown_token": "old"}
    mocker.patch.object(server_control, "exclusive_file_lock", lock)
    mocker.patch.object(runtime_state, "read_live", return_value=state)
    stop = mocker.patch.object(server_control, "request_stop")
    mocker.patch.object(server_control.time, "sleep")
    with ExitStack() as resources:
        server_control.acquire_replacing_server_lock(resources)
    stop.assert_called_once_with(state)
    assert len(attempts) == 3


def test_fresh_start_does_not_request_stop(state_path, mocker):
    stop = mocker.patch.object(server_control, "request_stop")
    with ExitStack() as resources:
        server_control.acquire_replacing_server_lock(resources)
    stop.assert_not_called()


def test_starting_server_without_state_waits_then_replaces(state_path, mocker):
    attempts = []

    @contextmanager
    def lock(path):
        attempts.append(path)
        if len(attempts) < 3:
            raise FileLockBusy("starting")
        yield

    state = {"pid": os.getpid() + 1, "started_at": 1}
    mocker.patch.object(server_control, "exclusive_file_lock", lock)
    mocker.patch.object(runtime_state, "read_live", side_effect=[None, state])
    mocker.patch.object(server_control.time, "sleep")
    stop = mocker.patch.object(server_control, "request_stop")
    with ExitStack() as resources:
        server_control.acquire_replacing_server_lock(resources)
    stop.assert_called_once_with(state)


def test_locked_server_timeout_does_not_delete_lock(state_path, mocker):
    mocker.patch.object(server_control, "exclusive_file_lock", side_effect=FileLockBusy("held"))
    mocker.patch.object(runtime_state, "read_live", return_value=None)
    with ExitStack() as resources, pytest.raises(RuntimeError, match="未.*释放"):
        server_control.acquire_replacing_server_lock(resources, timeout=0)


def test_legacy_windows_replacement_validates_identity_before_kill(state_path, mocker):
    if os.name != "nt":
        pytest.skip("Windows upgrade path")
    run = mocker.patch.object(server_control.subprocess, "run")
    run.return_value.returncode = 0
    server_control.terminate_legacy_windows_server({
        "pid": os.getpid() + 1, "started_at": 1234.5, "no_runtime": True,
    })
    script = run.call_args.args[0][-1]
    assert script.index("$processHandle") < script.index("$targetProcess.Kill()")
    assert "touchtrace\\.cli" in script
    assert "--no-runtime" in script
    assert "CreationDate" not in script  # compare held process handle's StartTime


def test_legacy_replacement_never_kills_current_process(state_path, mocker):
    run = mocker.patch.object(server_control.subprocess, "run")
    with pytest.raises(RuntimeError):
        server_control.terminate_legacy_windows_server({
            "pid": os.getpid(), "started_at": 1234.5, "no_runtime": True,
        })
    run.assert_not_called()


def test_real_process_releases_lock_on_replacement_request(state_path):
    code = '''
import sys, time
from pathlib import Path
from touchtrace.common import paths, runtime_state, server_control
from touchtrace.port.locks import exclusive_file_lock
p = Path(sys.argv[1])
paths.runtime_state_file = lambda: p
with exclusive_file_lock(p.with_suffix('.lock')):
    runtime_state.write('127.0.0.1', 18048, no_runtime=True)
    deadline = time.monotonic() + 15
    while not server_control.shutdown_requested():
        if time.monotonic() > deadline:
            raise RuntimeError('shutdown request never arrived')
        time.sleep(0.02)
    runtime_state.clear()
'''
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(state_path)],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        deadline = time.monotonic() + 10
        while not state_path.exists():
            assert child.poll() is None
            assert time.monotonic() < deadline
            time.sleep(0.02)
        with ExitStack() as resources:
            server_control.acquire_replacing_server_lock(resources, timeout=10)
            assert child.wait(timeout=5) == 0
            runtime_state.write("127.0.0.1", 18048, no_runtime=True)
            assert not server_control.shutdown_requested()
    finally:
        if child.poll() is None:
            child.kill()
            child.wait(timeout=5)
        if child.stderr:
            child.stderr.close()
