"""Local, instance-scoped shutdown requests for replacing a hardware server."""

import json
import logging
import os
import subprocess
import time
from contextlib import ExitStack

from touchtrace.common import paths, runtime_state
from touchtrace.common.logger import write_json_atomic
from touchtrace.port import processes
from touchtrace.port.locks import FileLockBusy, exclusive_file_lock

log = logging.getLogger(__name__)


def request_stop(state: dict) -> None:
    if state.get("shutdown_token"):
        write_json_atomic(
            paths.runtime_state_file().with_suffix(".shutdown.json"),
            {"pid": state["pid"], "token": state["shutdown_token"]},
        )
    elif processes.remote_shutdown_supported():
        processes.request_shutdown(state["pid"])
    else:
        terminate_legacy_windows_server(state)


def shutdown_requested() -> bool:
    """A request for an older instance never stops its replacement."""
    try:
        state = json.loads(paths.runtime_state_file().read_text(encoding="utf-8"))
        request = json.loads(
            paths.runtime_state_file().with_suffix(".shutdown.json").read_text(encoding="utf-8")
        )
        return (
            state.get("pid") == request.get("pid") == os.getpid()
            and bool(state.get("shutdown_token"))
            and state["shutdown_token"] == request.get("token")
        )
    except (OSError, ValueError, AttributeError):
        return False


def terminate_legacy_windows_server(state: dict) -> None:
    """Upgrade a pre-protocol, hardware-only Windows process by verified identity."""
    pid = state.get("pid")
    started = state.get("started_at")
    if (
        os.name != "nt" or state.get("no_runtime") is not True
        or type(pid) is not int or pid <= 0 or pid == os.getpid()
        or not isinstance(started, (int, float))
    ):
        raise RuntimeError("旧服务无法自动退出；请先关闭其终端，再重新启动。")
    # Only numeric values enter this fixed script. Hold the process handle while
    # checking creation time and command line so a recycled PID is not killed.
    script = r'''
$ErrorActionPreference = 'Stop'
$targetProcess = Get-Process -Id TARGET_PID -ErrorAction SilentlyContinue
if ($null -eq $targetProcess) { exit 0 }
$processHandle = $targetProcess.Handle
$info = Get-CimInstance Win32_Process -Filter 'ProcessId=TARGET_PID'
if ($null -eq $info) { exit 0 }
$command = [string]$info.CommandLine
$startSeconds = ([DateTimeOffset]$targetProcess.StartTime.ToUniversalTime()).ToUnixTimeMilliseconds() / 1000.0
if ($startSeconds -gt RECORD_STARTED -or RECORD_STARTED - $startSeconds -gt 300) {
    throw 'Recorded server process identity has changed'
}
if ($command -notmatch 'touchtrace\.cli' -or $command -notmatch '(?:^|\s)server(?:\s|$)' -or $command -notmatch '--no-runtime') {
    throw 'Recorded process is not a TouchTrace hardware server'
}
$targetProcess.Kill()
if (-not $targetProcess.WaitForExit(10000)) { throw 'Old server did not exit' }
'''.replace("TARGET_PID", str(pid)).replace("RECORD_STARTED", repr(float(started)))
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise RuntimeError("无法替换旧硬件服务：进程身份检查或退出操作失败。")


def acquire_replacing_server_lock(resources: ExitStack, *, timeout: float = 45) -> None:
    """Wait for the previous owner to release hardware before claiming its lock."""
    deadline = time.monotonic() + timeout
    requested = None
    path = paths.runtime_state_file().with_suffix(".lock")
    while True:
        try:
            resources.enter_context(exclusive_file_lock(path))
            return
        except FileLockBusy:
            state = runtime_state.read_live()
            if state is not None:
                identity = (state["pid"], state.get("started_at"), state.get("shutdown_token"))
                if state["pid"] == os.getpid():
                    raise RuntimeError("当前进程已经持有硬件服务锁。")
                if identity != requested:
                    log.info("正在替换旧硬件服务（PID %s），等待释放设备……", state["pid"], extra={"console": True})
                    request_stop(state)
                    requested = identity
            if time.monotonic() >= deadline:
                raise RuntimeError("旧硬件服务未在 45 秒内释放设备，替换未完成。")
            time.sleep(0.1)
