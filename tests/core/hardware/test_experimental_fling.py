from unittest.mock import Mock

import pytest

from touchtrace.core.hardware.arm import StylusArm
from touchtrace.core.hardware.transport import SerialTransport


def fake_arm(monkeypatch):
    arm = object.__new__(StylusArm)
    calls = []
    arm.position = lambda: (0, 0)
    arm.wait_idle = lambda: calls.append("idle")
    arm.experimental_wait_idle = lambda: calls.append("idle")
    arm.solenoid = Mock()
    arm.solenoid.press.side_effect = lambda: calls.append("press")
    arm.solenoid.release.side_effect = lambda: calls.append("off")
    arm.transport = Mock()
    values = {"$/PWM/speed_map": "0=0.00% 100=0.00% 500=50.00% 750=75.00% 1000=100.00%",
              "$/PWM/tool_num": "0", "$/PWM/output_pin": "gpio.32"}
    def send(cmd, response_lines):
        if cmd.startswith("M6"):
            name = "NoSpindle" if cmd == "M6 T100" else "PWM"
            response_lines.append("[MSG:INFO: Changed to spindle:" + name + "]")
        else:
            response_lines.append(cmd + "=" + values[cmd])
    arm.transport.send.side_effect = send
    arm._send = lambda cmd: calls.append(cmd)
    arm.transport.spindle_override.side_effect = lambda **kw: calls.append(
        "low" if kw["minimum"] else "reset")
    arm._linear_move = lambda *a, **kw: calls.append("move")
    arm._query_status = lambda: "<Run|FS:10000,75|Ov:100,100,10>"
    arm.transport.query_status.side_effect = lambda **kw: arm._query_status()
    monkeypatch.setattr("touchtrace.core.hardware.arm.time.sleep", lambda _: None)
    return arm, calls


def test_override_is_between_motion_and_coil_off(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    result = arm.experimental_fling_to(0, 100)
    assert calls.index("move") < calls.index("low")
    assert calls[-3:] == ["off", "idle", "reset"]
    assert "|Ov:100,100,10>" in result["status_after_override"]


def test_motion_failure_releases_before_reset(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm._linear_move = Mock(side_effect=RuntimeError("motion failed"))
    with pytest.raises(RuntimeError):
        arm.experimental_fling_to(0, 100)
    assert calls[-3:] == ["off", "idle", "reset"]


def test_missing_zero_map_never_presses(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm.transport.send.side_effect = lambda cmd, response_lines: None
    with pytest.raises(Exception, match="configuration not verified"):
        arm.experimental_fling_to(0, 100)
    assert "press" not in calls


def test_no_reset_if_coil_off_fails(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm.solenoid.release.side_effect = [None, RuntimeError("off failed")]
    with pytest.raises(RuntimeError):
        arm.experimental_fling_to(0, 100)
    assert calls.count("reset") == 1  # initial reset, never the final reset


def test_short_path_rejected_before_energizing(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    with pytest.raises(ValueError):
        arm.experimental_fling_to(0, 20)
    assert calls == []


@pytest.mark.parametrize("delay", [0, -1, 0.3, float("nan"), True])
def test_bad_delay_rejected_before_io(monkeypatch, delay):
    arm, calls = fake_arm(monkeypatch)
    with pytest.raises(ValueError):
        arm.experimental_fling_to(0, 100, release_delay=delay)
    assert calls == []


def test_realtime_override_does_not_read_acknowledgments():
    serial = Mock()
    serial.write.side_effect = lambda payload: len(payload)
    transport = SerialTransport(serial)
    transport.spindle_override(minimum=True)
    transport.spindle_override(minimum=False)
    assert [call.args[0] for call in serial.write.call_args_list] == [b"\x9b" * 9, b"\x99"]
    serial.read.assert_not_called()
    assert transport._synchronized


@pytest.mark.parametrize("motion_fails", [False, True])
@pytest.mark.parametrize("multiplier", [1.2, 1.5])
def test_fast_trial_restores_axis_limits(monkeypatch, motion_fails, multiplier):
    arm, calls = fake_arm(monkeypatch)
    values = {f"$/axes/{axis}/max_rate_mm_per_min": "10000.000000" for axis in ("x", "y")}
    def send(cmd, response_lines=None):
        if response_lines is not None:
            response_lines.append(cmd + "=" + values[cmd])
        else:
            key, value = cmd.split("=", 1)
            values[key] = value
    arm.transport.send.side_effect = send
    def motion(*args, **kwargs):
        assert kwargs["feed"] == int(10000 * multiplier)
        assert kwargs["release_delay"] == .15
        assert all(float(v) == int(10000 * multiplier) for v in values.values())
        if motion_fails:
            raise RuntimeError("motion failed")
        return {}
    arm._experimental_fling_at_feed = motion
    if motion_fails:
        with pytest.raises(RuntimeError, match="motion failed"):
            arm.experimental_fling_to(0, 100, release_delay=.15, speed_multiplier=multiplier)
    else:
        assert arm.experimental_fling_to(0, 100, release_delay=.15, speed_multiplier=multiplier)["axis_limits_restored"]
    assert all(float(v) == 10000 for v in values.values())


def test_slow_fast_queues_both_segments_before_position_trigger(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm._linear_move = lambda x, y, speed: calls.append(("move", x, y, speed))
    arm._query_status = lambda: "<Run|WPos:0,40,0|FS:10000,750>"
    result = arm.experimental_fling_to(0, 100, profile="slow_fast")
    first = calls.index(("move", 0, 12, 3000))
    assert calls[first + 1] == ("move", 0, 100, 10000)
    assert calls[first + 2] == "low"
    assert result["release_trigger_mm"] == 35
    assert result["release_delay_s"] is None


def test_slow_fast_failed_position_still_releases(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm._query_status = lambda: "<Idle|WPos:0,100,0|FS:0,750>"
    with pytest.raises(Exception, match="Motion ended"):
        arm.experimental_fling_to(0, 100, profile="slow_fast")
    assert calls[-3:] == ["off", "idle", "reset"]


def test_three_speed_segments_queue_without_idle_between(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm._linear_move = lambda x, y, speed: calls.append(("move", x, y, speed))
    arm._query_status = lambda: "<Run|WPos:0,50,0|FS:10000,750>"
    result = arm.experimental_fling_to(0, 100, profile="slow_medium_fast")
    first = calls.index(("move", 0, 8, 3000))
    assert calls[first:first + 4] == [("move", 0, 8, 3000),
                                    ("move", 0, 16, 6000),
                                    ("move", 0, 100, 10000), "low"]
    assert result["release_trigger_mm"] == 29.5


def test_batch_prepares_once_and_clears_scope_after_failure(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    with pytest.raises(RuntimeError, match="abort"):
        with arm.experimental_fling_batch():
            arm.experimental_fling_to(0, 70)
            arm.experimental_fling_to(0, 70)
            raise RuntimeError("abort")
    assert not arm._fling_batch_prepared
    commands = [c.args[0] for c in arm.transport.send.call_args_list]
    assert commands.count("$/PWM/speed_map") == 1
    assert commands.count("M6 T100") == 1
    assert calls.count("press") == 2
    assert calls.count("off") == 3  # initial preparation plus each swipe
    arm.experimental_fling_to(0, 70)
    commands = [c.args[0] for c in arm.transport.send.call_args_list]
    assert commands.count("$/PWM/speed_map") == 2


def test_short_three_stage_path_releases_at_configured_position(monkeypatch):
    arm, calls = fake_arm(monkeypatch)
    arm._query_status = lambda: "<Run|WPos:0,30,0|FS:10000,750>"
    result = arm.experimental_fling_to(0, 43, profile="slow_medium_fast")
    assert result["fast_distance_mm"] == 27
    assert result["release_trigger_mm"] == 29.5
    arm.transport.query_status.assert_called_with(initial_delay=0.01)
    assert calls.index("low") < len(calls) - 3
