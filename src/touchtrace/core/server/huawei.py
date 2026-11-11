"""Local-only Huawei capability configuration and observed navigation tests."""

import asyncio
import base64
import time

from starlette.responses import JSONResponse

from touchtrace.common.phone_profile import is_huawei
from touchtrace.core.bridge.handler import json_or_none
from touchtrace.core.orchestration.huawei import NAV_ACTIONS


def register(mcp, touchtrace):
    def phone():
        if not is_huawei() or touchtrace.rig.huawei_phone is None:
            raise RuntimeError("Start with touchtrace huawei first")
        return touchtrace.rig.huawei_phone

    @mcp.custom_route("/api/huawei/experimental-fling", methods=["POST"])
    async def experimental_fling(request):
        """One fixed, central upward path; not exposed to autonomous agents."""
        try:
            phone()
            body = await json_or_none(request)
            if (not isinstance(body, dict)
                or body.get("experiment") != "release-during-motion"
                or set(body) - {"experiment", "release_delay", "speed_multiplier", "profile", "repetitions", "observe"}):
                raise ValueError("Explicit release-during-motion experiment required")
            delay = body.get("release_delay", 0.2)
            if isinstance(delay, bool) or not isinstance(delay, (int, float)) or not 0.03 <= delay <= 0.25:
                raise ValueError("release_delay must be between 0.03 and 0.25 seconds")
            multiplier = body.get("speed_multiplier", 1.0)
            if isinstance(multiplier, bool) or multiplier not in (1.0, 1.2, 1.5):
                raise ValueError("speed_multiplier must be 1.0, 1.2 or 1.5")
            profile = body.get("profile", "constant")
            if profile not in ("constant", "slow_fast", "slow_medium_fast") or (profile != "constant" and multiplier != 1.0):
                raise ValueError("slow_fast requires baseline speed")
            repetitions = body.get("repetitions", 1)
            if type(repetitions) is not int or repetitions not in (1, 2):
                raise ValueError("This experiment accepts one or two repetitions")
            observe = body.get("observe", True)
            if type(observe) is not bool:
                raise ValueError("observe must be a boolean")
            report = {}

            def act():
                rig = touchtrace.rig
                rig.require_hardware()
                t = rig.require_transforms()
                ex, ey = t.pct_to_grbl_mm(0.5, 0.18)
                if profile == "slow_medium_fast":
                    _, (ex, ey) = rig.inertial_swipe_path()
                runs = []
                batch_start = time.monotonic()
                with rig.require_arm().experimental_fling_batch():
                    for index in range(repetitions):
                        arm = rig.require_arm()
                        arm.rapid_to(*t.pct_to_grbl_mm(0.5, 0.82))
                        arm.experimental_wait_idle()
                        began = time.monotonic() - batch_start
                        item = rig.require_arm().experimental_fling_to(
                            ex, ey, release_delay=delay, speed_multiplier=multiplier, profile=profile)
                        item.update(repetition=index + 1, began_at_s=began,
                                    ended_at_s=time.monotonic() - batch_start)
                        runs.append(item)
                if repetitions == 1:
                    report.update(runs[0])
                else:
                    report.update(repetitions=repetitions, runs=runs,
                                  observation="after_batch_only" if observe else "disabled")
                return f"Completed {repetitions} experimental upward flings"

            if not observe:
                def run_without_view():
                    with touchtrace.rig.engaged():
                        return act()
                await asyncio.to_thread(run_without_view)
                return JSONResponse({"status": "ok", "experiment": report, "jpeg": None})
            result = await asyncio.to_thread(touchtrace._observed, act)
            return JSONResponse({"status": "ok", "experiment": report,
                "jpeg": base64.b64encode(result.jpeg).decode() if result.jpeg else None})
        except (RuntimeError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=409)

    @mcp.custom_route("/api/huawei/capabilities", methods=["GET", "POST"])
    async def capabilities(request):
        try:
            selected = phone()
            if request.method == "POST":
                body = await json_or_none(request)

                def configure():
                    with touchtrace.rig.locked():
                        selected.configure(body)

                await asyncio.to_thread(configure)
            return JSONResponse(
                {"status": "ok", **selected.capabilities(touchtrace.rig)}
            )
        except (RuntimeError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=409)

    @mcp.custom_route("/api/huawei/navigation/test", methods=["POST"])
    async def test_navigation(request):
        try:
            selected = phone()
            body = await json_or_none(request)
            if not body or body.get("action") not in NAV_ACTIONS:
                raise ValueError("Choose home_screen, go_back or recent_apps")
            action = body["action"]

            def execute():
                # _observed owns the motion lock. Re-acquire it before issuing
                # a token, refusing confirmation if configuration changed.
                before = selected.fingerprint(touchtrace.rig)
                result = touchtrace.huawei_navigation(action, setup_test=True)
                with touchtrace.rig.locked():
                    if before != selected.fingerprint(touchtrace.rig):
                        raise RuntimeError(
                            "Calibration/settings changed during the test; retry"
                        )
                    token = selected.record_test(action, touchtrace.rig)
                return result, token

            result, token = await asyncio.to_thread(execute)
            return JSONResponse(
                {
                    "status": "ok",
                    "action": action,
                    "test_id": token,
                    "message": result.text,
                    "jpeg": base64.b64encode(result.jpeg).decode()
                    if result.jpeg
                    else None,
                }
            )
        except (RuntimeError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=409)

    @mcp.custom_route("/api/huawei/navigation/confirm", methods=["POST"])
    async def confirm_navigation(request):
        try:
            selected = phone()
            body = await json_or_none(request)
            if (
                not body
                or body.get("action") not in NAV_ACTIONS
                or not isinstance(body.get("test_id"), str)
            ):
                raise ValueError("A navigation test result is required")
            with touchtrace.rig.locked():
                selected.confirm(body["action"], body["test_id"], touchtrace.rig)
            return JSONResponse(
                {"status": "ok", **selected.capabilities(touchtrace.rig)}
            )
        except (RuntimeError, ValueError) as error:
            return JSONResponse({"error": str(error)}, status_code=409)
