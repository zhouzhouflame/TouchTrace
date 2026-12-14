"""Offline tests for USB targeting and HarmonyOS screen-state evidence."""

import subprocess
from unittest.mock import Mock

import pytest

from touchtrace.taskboard import screen

USB = "phone1\tUSB\tConnected\tlocalhost\thdc\n"
WINDOWS = """
SCBDesktop6 0 2823 12 2001 1 0 2 0 [ 0 0 1128 2444 ]
MapMain0 0 2136 141 1 1 0 101 0 [ 0 0 1128 2444 ]
SCBScreenLock12 0 2823 18 2110 1 0 2000 0 [ 0 0 1128 2444 ]
"""


def test_select_usb_ignores_uart_and_unauthorized_devices():
    targets = "COM4 UART Ready unknown hdc\nother USB Unauthorized localhost hdc\n"
    assert screen.select_usb(targets + USB) == "phone1"


@pytest.mark.parametrize(
    "targets",
    [
        "",
        "COM1 UART Ready unknown hdc\n",
        "phone1 USB Unauthorized localhost hdc\n",
        "192.0.2.1:5555 TCP Connected localhost hdc\n",
        "-t USB Connected localhost hdc\n",
        "invalid;token USB Connected localhost hdc\n",
        USB + "phone2 USB Connected localhost hdc\n",
    ],
)
def test_select_usb_requires_unambiguous_connected_usb(targets):
    with pytest.raises(screen.ScreenError):
        screen.select_usb(targets)


@pytest.mark.parametrize("state,previous", [("SLEEP", "AWAKE"), ("AWAKE", "SLEEP")])
def test_power_state_uses_current_state_not_transition_log(state, previous):
    dump = (
        f"POWER STATE DUMP:\r\nState: {previous}   Reason: INIT\r\n"
        f"  Current State: {state}\r\nState: {previous}   Time: 100\r\n"
    )
    assert screen.power_state(dump) == state


@pytest.mark.parametrize(
    "dump",
    [
        "",
        "State: SLEEP",
        "Current State: UNKNOWN",
        "Current State: INACTIVE",
        "Current State: AWAKE\nCurrent State: SLEEP",
    ],
)
def test_power_state_does_not_guess_from_partial_data(dump):
    with pytest.raises(screen.ScreenError):
        screen.power_state(dump)


@pytest.mark.parametrize("wid,expected", [(18, "locked"), (12, "home"), (141, "app")])
def test_focus_state_uses_focus_id_even_with_a_lock_window_present(wid, expected):
    assert screen.focus_state(WINDOWS + f"Focus window: {wid}\n") == expected


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        "Focus window: -1\n",
        "Focus window: 999\n",
        "Focus window: 141\nFocus window: 18\n",
        "OtherApp 0 411 141 1 1 0 4 0 [ 0 0 1128 2444 ]\nFocus window: 141",
        "SystemUI 0 2823 99 2100 1 0 2001 0 [ 0 0 1128 2444 ]\nFocus window: 99",
    ],
)
def test_missing_or_ambiguous_focus_cannot_prove_unlock(suffix):
    with pytest.raises(screen.ScreenError):
        screen.focus_state(WINDOWS + suffix)


@pytest.fixture
def hdc(monkeypatch):
    run = Mock()
    monkeypatch.setattr(screen.shutil, "which", lambda _: "test-hdc")
    monkeypatch.setattr(screen.subprocess, "run", run)
    return run


def test_missing_executable_does_not_dispatch(monkeypatch, hdc):
    monkeypatch.setattr(screen.shutil, "which", lambda _: None)
    with pytest.raises(screen.ScreenError):
        screen.run_hdc("list", "targets", "-v")
    hdc.assert_not_called()


@pytest.mark.parametrize(
    "failure",
    [
        subprocess.CompletedProcess([], 1, "", "connection lost"),
        subprocess.CompletedProcess([], 0, "[Fail] device offline", ""),
        subprocess.CompletedProcess([], 0, "", "[Error] target unavailable"),
        subprocess.TimeoutExpired(["test-hdc"], 3),
        OSError("cannot launch hdc"),
    ],
)
def test_hdc_failures_are_explicit_and_do_not_replay_commands(hdc, failure):
    if isinstance(failure, Exception):
        hdc.side_effect = failure
    else:
        hdc.return_value = failure
    with pytest.raises(screen.ScreenError):
        screen.run_hdc("-t", "phone1", "shell", "power-shell", "suspend")
    hdc.assert_called_once()


def test_hdc_passes_fixed_target_and_timeout_without_shell(hdc):
    hdc.return_value = subprocess.CompletedProcess([], 0, "Current State: SLEEP\n", "")
    args = (
        "-t",
        "phone1",
        "shell",
        "hidumper",
        "-s",
        "PowerManagerService",
        "-a",
        "-s",
    )
    assert screen.run_hdc(*args).strip() == "Current State: SLEEP"
    hdc.assert_called_once()
    assert list(hdc.call_args.args[0]) == ["test-hdc", *args]
    assert hdc.call_args.kwargs["timeout"] > 0
    assert not hdc.call_args.kwargs.get("shell")
