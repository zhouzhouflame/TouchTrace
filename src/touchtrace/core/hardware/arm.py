"""
GRBL stylus arm controller for phone touch automation.

The arm owns the GRBL serial transport and the X/Y gantry, and exposes the
high-level touch gestures (tap, double-tap, long-press, swipe, move). The
touch (Z) itself is a solenoid driven through the spindle PWM pin — that
actuator lives in :class:`touchtrace.core.hardware.solenoid.Solenoid`, which
this class composes and drives. There is no stepper Z axis and no Z depth to
calibrate — the solenoid stroke is mechanical.

IMPORTANT: The arm must be calibrated before use (`touchtrace setup hardware`).
Calibration determines only the X/Y mapping: which arm axis maps to
which phone axis (e.g. arm X+ = phone right, arm Y+ = phone down).
Place the phone aligned with the arm axes, no rotation — portrait or
landscape both work.

During calibration, the user manually positions the stylus right above
the center orange circle on the phone — this becomes arm position (0, 0).
After calibration, phone directions (right/left/up/down) are mapped
to arm axes automatically.
"""

from contextlib import contextmanager

import logging
import math
import re
import time

import serial

from touchtrace.core.hardware._validation import (
    require_finite,
    validate_dwell,
    validate_move,
)
from touchtrace.core.hardware.device import (
    DeviceNotFound,
    DeviceTimeout,
    ProtocolError,
)
from touchtrace.core.hardware.grbl import candidate_ports, detect_grbl
from touchtrace.core.hardware.solenoid import Solenoid
from touchtrace.core.hardware.transport import SerialTransport

log = logging.getLogger(__name__)


# ─── G-code templates ────────────────────────────────────────
# Transport + XY motion only. Solenoid (M3/M5) G-code lives in solenoid.py.

GCODE_SET_ORIGIN = "G92 X0.0 Y0.0 Z0"
GCODE_SET_WORK_POS = "G92 X{x:.3f} Y{y:.3f} Z0"  # declare current pos = (x, y)
GCODE_MM_UNITS = "G21"
GCODE_ABSOLUTE = "G90"
GCODE_DEFAULT_F = "F8000"
GCODE_IDLE_DELAY = "$1=250"
GCODE_UNLOCK = "$X"
GCODE_VERSION = "$I"
# Absolute moves carry their own G90 (symmetric with the G91 relative
# templates below): the modal invariant lives in the G-code line itself,
# so a lost ack that leaves the board latched in G91 can't turn a later
# absolute move into a ~30mm relative one. GRBL accepts combined modal
# words on one line.
GCODE_FAST_MOVE = "G90G0 X{x:.3f}Y{y:.3f}F{f}"  # rapid XY (G0)
GCODE_LINEAR_MOVE = "G90G1 X{x:.3f}Y{y:.3f}F{f}"  # controlled XY (G1)
GCODE_REL_FAST = "G91G0 X{x:.3f}Y{y:.3f}"  # relative rapid
GCODE_REL_LINEAR = "G91G1 X{x:.3f}Y{y:.3f}F{f}"  # relative linear
GCODE_DWELL = "G4 P{s}"  # dwell for s seconds (planner-side)


def _position_field(status: str, field: str) -> tuple[float, float] | None:
    """Read a complete XY[Z] status field, never a numeric prefix of junk."""
    match = re.search(rf"\|{field}:([^|>]*)", status)
    if match is None:
        return None
    try:
        coordinates = [float(value) for value in match[1].split(",")]
        if len(coordinates) not in (2, 3) or not all(map(math.isfinite, coordinates)):
            raise ValueError("invalid coordinates")
    except ValueError as exc:
        raise ProtocolError(f"Cannot parse {field} position from: {status}") from exc
    return coordinates[0], coordinates[1]


# ─── Main class ──────────────────────────────────────────────


class StylusArm:
    # Gesture timing (seconds) — how long the solenoid stays on the glass for
    # each gesture. The solenoid's own electrical/mechanical constants (strike
    # duty, hold duty, rebound) live in solenoid.Solenoid.
    TAP_DURATION = 0.10  # single-tap contact window, seconds
    DOUBLE_TAP_DURATION = 0.08
    LONG_PRESS_DURATION = 1.2  # iOS/Android threshold ~500ms, 800~1000ms is safe
    SWIPE_DISTANCE = 15  # mm, default swipe length
    MOVE_DIRECTIONS = (
        None  # set by set_direction_mapping() — maps phone directions to arm (x, y)
    )
    MOVE_DISTANCES = {
        "large": 20,  # half the screen away
        "medium": 8,  # a few icons away
        "small": 3,  # one icon away
        "nudge": 1,  # fine-tune
    }
    INERTIAL_DISTANCE_MM = 88.0
    INERTIAL_RELEASE_MM = 29.5

    SWIPE_SPEEDS = {
        "slow": 3000,  # scroll, careful drag
        "medium": 6000,  # normal swipe (~100 mm/s)
        "fast": 10000,  # fling, page switch
    }

    def __init__(self, port: str | None = None, baudrate: int = 115200) -> None:
        if port is None:
            port = detect_grbl()
        if port is None:
            # No ports at all ≠ ports that didn't answer as GRBL: the
            # first almost always means the board isn't plugged in or
            # isn't powered, and "specify port manually" would send the
            # user hunting for a port that doesn't exist.
            if not candidate_ports():
                raise DeviceNotFound(
                    "GRBL device not found — no serial ports detected; "
                    "is the control board plugged into USB and its 12V "
                    "power on?"
                )
            raise DeviceNotFound("GRBL device not found, please specify port manually")

        try:
            self.ser = serial.Serial(port, baudrate, timeout=3)
        except (serial.SerialException, OSError) as exc:
            raise DeviceNotFound(f"Cannot open GRBL port {port}: {exc}") from exc
        try:
            self.transport = SerialTransport(self.ser)
            self.port = port
            # The Z executor: a solenoid driven over this arm's GRBL channel.
            self.solenoid = Solenoid(send=self._send, dwell=self._dwell)
            time.sleep(2)
            self.transport.reset_input_buffer()
        except BaseException:
            # Same rule Camera.__init__ follows: a failure after the open
            # (cable yanked during the settle) must not leave the port
            # handle claimed until GC — an immediate reconnect would find
            # it still held (exclusive on Windows COM).
            self.ser.close()
            raise
        log.info(f"Arm connected: {port}")

    # ─── Low-level communication ─────────────────────────────
    # Wire mechanics (send/ok handshake, status query, the port lock)
    # live in SerialTransport; these thin delegates keep the arm's
    # internal call sites and the solenoid binding unchanged.

    def _send(self, cmd: str, wait_ok: bool = True, optional: bool = False) -> None:
        self.transport.send(cmd, wait_ok=wait_ok, optional=optional)

    def _query_status(self) -> str:
        return self.transport.query_status()

    def health(self) -> bool:
        """Live check: does the board answer a status query right now?
        Distinguishes a cable pulled mid-session from 'was connected once'
        (see the Device protocol in ``device.py``)."""
        try:
            return self._query_status() != ""
        except Exception:
            return False

    def wait_idle(self, timeout: float = 10) -> None:
        """Poll until GRBL reports Idle status."""
        time.sleep(0.01)  # let GRBL transition from Idle→Run after buffering
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self._query_status()
            if "Idle" in status:
                return
            time.sleep(0.1)
        raise DeviceTimeout(f"Arm not idle after {timeout}s")

    def position(self) -> tuple[float, float]:
        """Return current (x, y) in work coordinates (WPos).

        GRBL reports MPos (machine position) and/or WPos (work position).
        All G-code moves use WPos (set by G92), so we must return WPos.
        If GRBL reports WPos directly, use it. Otherwise compute from
        MPos - WCO (work coordinate offset).
        """
        status = self._query_status()

        # Try WPos first (GRBL $10=0)
        work = _position_field(status, "WPos")
        if work is not None:
            return work

        # Fall back to MPos - WCO
        machine = _position_field(status, "MPos")
        offset = _position_field(status, "WCO")
        if machine is not None and offset is not None:
            x, y = machine[0] - offset[0], machine[1] - offset[1]
            if not math.isfinite(x) or not math.isfinite(y):
                raise ProtocolError(f"Nonfinite work position from: {status}")
            return x, y

        if machine is not None:
            # No WCO available — configure GRBL to report WPos with $10=0
            log.warning(
                "[GRBL] board not reporting WPos or WCO — position may be "
                "wrong; set $10=0 for WPos reporting"
            )
            return machine

        raise ProtocolError(f"Cannot parse position from: {status}")

    # ─── Initialization ──────────────────────────────────────

    def setup(self) -> None:
        """
        1. Wait for startup message
        2. Query version to confirm connection
        3. Set origin, units, coordinate mode
        """
        # Wait and read startup message
        time.sleep(0.5)
        startup = self.transport.read_startup()
        if startup.strip():
            log.debug(f"[GRBL] startup banner: {startup.strip()}")

        self._send(GCODE_VERSION)

        status = self._query_status()
        if "Alarm" in status:
            log.debug("[GRBL] alarm detected, unlocking...")
            self.unlock()

        self._send(GCODE_SET_ORIGIN)
        self._send(GCODE_MM_UNITS)
        self._send(GCODE_ABSOLUTE)
        self._send(GCODE_DEFAULT_F)
        # $-settings are firmware-owned: FluidNC takes them from YAML and
        # rejects live writes (error:3 "Invalid $ statement" / error:162
        # "Read-only"), while bare GRBL accepts them. Send best-effort so both
        # work — same rationale as the solenoid's $32/$30 in configure().
        self._send(GCODE_IDLE_DELAY, optional=True)  # $1=250 motor idle delay
        self._send("$10=0", optional=True)  # report WPos in status (not MPos)

        self.solenoid.configure()  # spindle PWM mode + range, coil off

        log.info("Arm setup complete")

    def set_direction_mapping(self, right_vec: tuple, down_vec: tuple) -> None:
        """Build MOVE_DIRECTIONS from calibrated right/down vectors."""
        rx, ry = right_vec
        dx, dy = down_vec
        self.MOVE_DIRECTIONS = {
            "right": (rx, ry),
            "left": (-rx, -ry),
            "bottom": (dx, dy),
            "top": (-dx, -dy),
            "top-left": (-rx - dx, -ry - dy),
            "top-right": (rx - dx, ry - dy),
            "bottom-left": (-rx + dx, -ry + dy),
            "bottom-right": (rx + dx, ry + dy),
        }

    def unlock(self) -> None:
        """Clear alarm lock.

        Uses $X (kill alarm) instead of $H (homing cycle) because
        this pen plotter has no limit switches — $H would run the
        axes into the frame and stall.
        """
        self._send(GCODE_UNLOCK)

    def set_origin(self) -> None:
        """Set current position as coordinate origin (move stylus to target first)."""
        self._send(GCODE_SET_ORIGIN)
        log.debug("Origin set to current position")

    def set_work_position(self, x: float, y: float) -> None:
        """Declare the current physical position to be work coordinate (x, y).

        G92 shifts the work coordinate system without moving the arm. Used on
        warm-start reconnect to re-pin the calibrated frame from the known
        park-spot resting position (see ``HardwareRig.restore_park_origin``).
        """
        require_finite(x=x, y=y)
        self._send(GCODE_SET_WORK_POS.format(x=x, y=y))
        log.debug("Work position set to (%.3f, %.3f)", x, y)

    def return_to_origin(self) -> None:
        """Fast-move back to (0, 0) and wait for motion to settle."""
        self.rapid_to(0, 0)
        self.wait_idle()

    # ─── Basic motions ──

    def _dwell(self, seconds: float) -> None:
        """Hold position for duration (GRBL-side timing, 50ms granularity).
        G4 is a sync barrier: drains the planner first, then dwells.
        _send() blocks until the dwell completes.
        """
        validate_dwell(seconds)
        self._send(GCODE_DWELL.format(s=seconds))

    def rapid_to(self, x: float, y: float, speed: int = 8000) -> None:
        """Rapid move to a work coordinate without touching the screen (G0).
        Pen must be up first. Public: the orchestration and calibration
        layers drive every calibrated-coordinate positioning move with it."""
        validate_move(x, y, speed)
        self._send(GCODE_FAST_MOVE.format(x=x, y=y, f=speed))

    def _linear_move(self, x: float, y: float, speed: int = 8000) -> None:
        """Linear move at controlled speed (G1) — used for a swipe slide while
        the solenoid holds the tip down."""
        validate_move(x, y, speed)
        self._send(GCODE_LINEAR_MOVE.format(x=x, y=y, f=speed))

    def jog(self, dx: float, dy: float) -> None:
        """Relative rapid move of (dx, dy) mm, then wait for it to settle.

        The relative-move primitive: `move()` routes its calibrated
        direction vectors through it, and `touchtrace testdrive` drives it
        directly — raw arm axes, before any direction mapping exists.
        Restores absolute mode so the relative G91 can't leak into later
        absolute moves — in a finally, because the G91 may have latched
        even when the ack was lost (DeviceTimeout), and a later bare
        absolute move would then execute as a ~30mm relative one."""
        require_finite(dx=dx, dy=dy)
        try:
            self._send(GCODE_REL_FAST.format(x=dx, y=dy))
        finally:
            self._send(GCODE_ABSOLUTE)
        self.wait_idle()

    # ─── Public API (for AI agent) ─────────────────────────

    def move(self, direction: str, distance: str = "medium") -> None:
        """Move stylus relative to current position.
        direction: 'top', 'bottom', 'left', 'right',
                   'top-left', 'top-right', 'bottom-left', 'bottom-right'
        distance: 'large', 'medium', 'small', 'nudge'
        """
        if self.MOVE_DIRECTIONS is None:
            raise RuntimeError("MOVE_DIRECTIONS not set — run calibration first")
        mx, my = self.MOVE_DIRECTIONS[direction]
        d = self.MOVE_DISTANCES[distance]
        # Normalize diagonal vectors so actual distance matches intended distance
        mag = (mx**2 + my**2) ** 0.5 or 1
        self.jog(mx / mag * d, my / mag * d)

    def tap(self) -> None:
        """Single tap at current position."""
        self.solenoid.tap(self.TAP_DURATION)
        self.wait_idle()

    def double_tap(self) -> None:
        """Double tap at current position.

        One solenoid double-tap: two strikes separated only by a brief
        contact-breaking lift (not the full spring-clear release), so
        down-to-down stays well under the iOS ~300ms double-tap window and the
        pair registers as one double-tap instead of two single taps.
        """
        self.solenoid.double_tap(self.DOUBLE_TAP_DURATION)
        self.wait_idle()

    def long_press(self) -> None:
        """Long press at current position."""
        self.solenoid.press_and_hold(self.LONG_PRESS_DURATION)
        self.wait_idle()

    def swipe(self, direction: str, speed: str = "medium") -> None:
        """Swipe from current position in a cardinal direction.
        direction: 'top', 'bottom', 'left', 'right'
        speed: 'slow', 'medium', 'fast'
        """
        if self.MOVE_DIRECTIONS is None:
            raise RuntimeError("MOVE_DIRECTIONS not set — run calibration first")
        mx, my = self.MOVE_DIRECTIONS[direction]
        d = self.SWIPE_DISTANCE
        mag = (mx**2 + my**2) ** 0.5 or 1
        dx = mx / mag * d
        dy = my / mag * d
        f = self.SWIPE_SPEEDS[speed]
        validate_move(dx, dy, f)
        # pressed() holds the tip down (at HOLD_S) for the slide and guarantees
        # release even on error, so a failed slide can't leave the coil hot.
        with self.solenoid.held():
            try:
                self._send(GCODE_REL_LINEAR.format(x=dx, y=dy, f=f))  # XY slide
            finally:
                # Same modal guarantee as jog(): restore absolute mode even
                # when the slide's ack was lost, or a later bare absolute
                # move executes as a relative one.
                self._send(GCODE_ABSOLUTE)

    def experimental_fling_to(self, x: float, y: float, *, release_delay: float = 0.2,
                              speed_multiplier: float = 1.0, profile: str = "constant") -> dict:
        """Opt-in fling, with temporary axis limits for faster comparisons."""
        require_finite(speed_multiplier=speed_multiplier, release_delay=release_delay)
        if speed_multiplier not in (1.0, 1.2, 1.5):
            raise ValueError("speed_multiplier must be 1.0, 1.2 or 1.5")
        if not 0.03 <= release_delay <= 0.25:
            raise ValueError("release_delay must be between 0.03 and 0.25 seconds")
        if profile not in ("constant", "slow_fast", "slow_medium_fast"):
            raise ValueError("profile must be constant, slow_fast or slow_medium_fast")
        if profile != "constant" and speed_multiplier != 1.0:
            raise ValueError("slow_fast currently uses the baseline top speed")
        feed = int(self.SWIPE_SPEEDS["fast"] * speed_multiplier)
        validate_move(x, y, feed)
        if speed_multiplier == 1.0:
            return self._experimental_fling_at_feed(x, y, release_delay=release_delay, feed=feed, profile=profile)
        self.wait_idle()
        saved = {}
        for axis in ("x", "y"):
            command = f"$/axes/{axis}/max_rate_mm_per_min"
            lines = []
            self.transport.send(command, response_lines=lines)
            values = [line.split("=", 1)[1] for line in lines
                      if line.lower().startswith(command.lower() + "=")]
            if len(values) != 1 or float(values[0]) != 10000.0:
                raise ProtocolError(f"Unexpected axis limit: {command}: {lines}")
            saved[command] = values[0]
        changed = []
        try:
            for command in saved:
                changed.append(command)
                self.transport.send(command + f"={feed}")
                lines = []
                self.transport.send(command, response_lines=lines)
                if not any(line.lower().startswith(command.lower() + "=")
                           and float(line.split("=", 1)[1]) == feed for line in lines):
                    raise ProtocolError(f"Axis limit update not verified: {lines}")
            result = self._experimental_fling_at_feed(x, y, release_delay=release_delay, feed=feed, profile=profile)
            result["speed_multiplier"] = speed_multiplier
        finally:
            self.wait_idle()
            for command in reversed(changed):
                self.transport.send(command + "=" + saved[command])
        result["axis_limits_restored"] = True
        return result

    def experimental_wait_idle(self, timeout: float = 10) -> None:
        """Wait for completion without the normal 100 ms polling delays."""
        time.sleep(0.01)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.transport.query_status(initial_delay=0.01)
            if status.startswith("<Idle|"):
                return
            if status.startswith("<Alarm"):
                raise ProtocolError(f"Fling interrupted: {status}")
        raise DeviceTimeout(f"Arm not idle after {timeout}s")

    @contextmanager
    def experimental_fling_batch(self):
        """Prepare once for a batch held under the rig's hardware lock."""
        if getattr(self, "_fling_batch_prepared", False):
            raise RuntimeError("Nested fling batches are not supported")
        self._prepare_experimental_fling()
        self._fling_batch_prepared = True
        try:
            yield
        finally:
            self._fling_batch_prepared = False

    def _prepare_experimental_fling(self):
        self.experimental_wait_idle()
        self.solenoid.release()
        self.experimental_wait_idle()
        checks = {
            "$/PWM/speed_map": "0=0.00% 100=0.00% 500=50.00% 750=75.00% 1000=100.00%",
            "$/PWM/tool_num": "0",
            "$/PWM/output_pin": "gpio.32",
        }
        for command, expected in checks.items():
            lines = []
            self.transport.send(command, response_lines=lines)
            if not any(line.strip().lower() == (command + "=" + expected).lower() for line in lines):
                raise ProtocolError(f"Coil-off configuration not verified: {command}: {lines}")
        # v4.1.0 leaves the motion-time output callback unset at boot. A real
        # switch to the unwired channel and back initializes it. Both at M5.
        switch_lines = []
        restore_lines = []
        try:
            self.transport.send("M6 T100", response_lines=switch_lines)
        finally:
            self.transport.send("M6 T0", response_lines=restore_lines)
        if ("[MSG:INFO: Changed to spindle:NoSpindle]" not in switch_lines
            or "[MSG:INFO: Changed to spindle:PWM]" not in restore_lines):
            raise ProtocolError("Could not verify spindle ISR initialization")
        self.transport.spindle_override(minimum=False)

    def _experimental_fling_at_feed(self, x: float, y: float, *, release_delay: float, feed: int, profile: str = "constant") -> dict:
        """Try spring release during motion with a verified zero-duty map.

        Requires the dedicated coil-off.yaml configuration. Kept
        separate from normal gestures until observed on the actual actuator.
        Requires a long, bounded path supplied by the calibrated caller.
        """
        validate_move(x, y, feed)
        require_finite(release_delay=release_delay)
        if not 0.03 <= release_delay <= 0.25:
            raise ValueError("release_delay must be between 0.03 and 0.25 seconds")
        sx, sy = self.position()
        distance = math.hypot(x - sx, y - sy)
        minimum_distance = 40 if profile == "slow_medium_fast" else 65
        if not minimum_distance <= distance <= 150:
            raise ValueError(f"Experimental fling requires a {minimum_distance}-150 mm path")
        if not getattr(self, "_fling_batch_prepared", False):
            self._prepare_experimental_fling()
        report = {"distance_mm": distance, "feed_mm_min": feed,
                  "release_delay_s": release_delay, "mapped_release_pwm_percent": 0.0,
                  "speed_map_verified": True, "isr_workaround": "M6 T100; M6 T0"}
        try:
            self.solenoid.press()
            self.experimental_wait_idle()
            started = time.monotonic()
            if profile in ("slow_fast", "slow_medium_fast"):
                # Queue collinear blocks without a dwell/idle barrier. First
                # A short lead-in at 3000 mm/min, then accelerate toward the fast
                # feed. Release based on reported position, not a timer that
                # would expire during the slow lead-in.
                slow_mm = 8.0 if profile == "slow_medium_fast" else 12.0
                fraction = slow_mm / distance
                self._linear_move(sx + (x - sx) * fraction,
                                  sy + (y - sy) * fraction, speed=3000)
                trigger_mm = 35.0
                if profile == "slow_medium_fast":
                    fraction = 16.0 / distance
                    self._linear_move(sx + (x - sx) * fraction,
                                      sy + (y - sy) * fraction, speed=6000)
                    trigger_mm = self.INERTIAL_RELEASE_MM
                self._linear_move(x, y, speed=feed)
                samples = []
                while time.monotonic() - started < 5:
                    # Short paths need a fresh response without the normal
                    # 100 ms pre-read pause, which can consume the fast segment.
                    status = self.transport.query_status(initial_delay=0.01)
                    xy = _position_field(status, "WPos")
                    if xy is None:
                        raise ProtocolError("slow_fast requires work-position reports")
                    progress = ((xy[0] - sx) * (x - sx) + (xy[1] - sy) * (y - sy)) / distance
                    samples.append({"elapsed_s": time.monotonic() - started,
                                    "progress_mm": progress, "status": status})
                    if not status.startswith("<Run|"):
                        raise ProtocolError("Motion ended before the release trigger")
                    if progress >= trigger_mm:
                        break
                else:
                    raise DeviceTimeout("Timed out waiting for fling release position")
                report.update(profile=profile, slow_distance_mm=slow_mm,
                              slow_feed_mm_min=3000, release_trigger_mm=trigger_mm,
                              release_delay_s=None, position_samples=samples)
                if profile == "slow_medium_fast":
                    report.update(medium_distance_mm=8.0, medium_feed_mm_min=6000,
                                  fast_distance_mm=distance - 16.0)
            else:
                self._linear_move(x, y, speed=feed)
                time.sleep(max(0, started + release_delay - time.monotonic()))
            self.transport.spindle_override(minimum=True)
            report["override_sent_at_s"] = time.monotonic() - started
            report["status_after_override"] = self.transport.query_status(initial_delay=0.01)
            self.experimental_wait_idle()
        finally:
            # Reset only AFTER acknowledged M5: otherwise the coil could press
            # down again during the remaining motion or on the final screen.
            self.solenoid.release()
            self.experimental_wait_idle()
            self.transport.spindle_override(minimum=False)
        report["status_after_cleanup"] = self.transport.query_status(initial_delay=0.01)
        return report

    def swipe_to(
        self,
        x: float,
        y: float,
        speed: str = "medium",
        start_dwell: float = 0.0,
        end_dwell: float = 0.0,
    ) -> None:
        """Swipe to an absolute work-coordinate (x, y) in mm: press, slide,
        release. Unlike :meth:`swipe` (relative cardinal direction), this
        slides to a caller-computed endpoint — used by the orchestrator with
        calibrated screen→arm mm coordinates.

        `start_dwell` (s) holds the tip stationary at the start AFTER contact,
        before the slide — so iOS registers a touch-down at that point before
        the drag. Needed for the left-edge back gesture: the interactive-pop
        recognizer only arms if the touch is seen at the edge first; a fast
        slide that starts moving on contact skips past the narrow edge zone.

        `end_dwell` (s) holds the tip pressed at the endpoint AFTER the slide,
        before release — iOS reads a bottom swipe-up-and-hold as "open the app
        switcher", while releasing on arrival reads as "go home". G4 is a sync
        barrier, so the dwell runs after the slide finishes and the release
        M-code queues after the dwell."""
        feed = self.SWIPE_SPEEDS[speed]
        validate_move(x, y, feed)
        validate_dwell(start_dwell)
        validate_dwell(end_dwell)
        with self.solenoid.held():
            if start_dwell:
                self._dwell(start_dwell)
            self._linear_move(x, y, speed=feed)
            if end_dwell:
                self._dwell(end_dwell)
        self.wait_idle()

    def lift_stylus(self) -> None:
        """Lift the stylus tip off the screen (release the Z actuator).

        The arm-level name for "release contact" — callers don't need to know
        Z is a solenoid. Used by teardown to clear the glass before homing.
        """
        self.solenoid.release()

    # Bounded backstop-release wait at close — never deadlock a teardown
    # behind an abandoned wire-lock holder (Camera.close precedent).
    CLOSE_LOCK_TIMEOUT_SECONDS = 2.0

    def close(self) -> None:
        """Release the coil (bounded, best-effort) and close the serial port.

        The M5 uses a bounded wire-lock acquire so a holder abandoned
        mid-read can't hang an atexit teardown. Sent or skipped, the port
        close is the real backstop: it unblocks any stuck reader and the
        DTR drop resets the board, coil included. No rebound dwell here —
        close queues no XY motion after the release."""
        try:
            self.transport.send_bounded(
                self.solenoid.GCODE_OFF,
                lock_timeout=self.CLOSE_LOCK_TIMEOUT_SECONDS,
            )
        except Exception:
            pass
        finally:
            self.transport.close()
