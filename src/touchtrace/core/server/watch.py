"""/api/phone/watch — HTTP route for phone-screen wake detection.

Thin wiring layer: detection logic lives in `Perception.watch()`,
backed by `touchtrace.core.vision.watchdog.Watchdog`. These routes cut
across the orchestration slices (perception polls, rig flips ready,
the facade sends the phone home), so they take the facade.

Designed to be polled by `touchtrace.agent.runtime.Runtime`. See that module for
the client-side loop.
"""

import asyncio
import logging
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import JSONResponse

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from touchtrace.core.orchestration import TouchTrace

log = logging.getLogger(__name__)


def register(mcp: "MCPServer", touchtrace: "TouchTrace") -> None:
    """Wire the /api/phone/watch route onto the MCPServer server."""

    @mcp.custom_route("/api/phone/watch", methods=["GET"])
    async def _watch(request: Request) -> JSONResponse:  # noqa: ARG001
        try:
            result = await asyncio.to_thread(touchtrace.perception.watch)
            return JSONResponse(result)
        except RuntimeError as e:
            log.debug("watch skipped: %s", e)
            return JSONResponse({"wake": False, "reason": ""})
        except Exception as e:
            log.exception("watch poll failed")
            return JSONResponse({"error": str(e)}, status_code=503)

    @mcp.custom_route("/api/phone/home", methods=["POST"])
    async def _home(request: Request) -> JSONResponse:  # noqa: ARG001
        try:
            await asyncio.to_thread(touchtrace.home_screen)
            return JSONResponse({"ok": True})
        except Exception as e:
            log.exception("home_screen failed")
            return JSONResponse({"error": str(e)}, status_code=503)

    @mcp.custom_route("/api/ready", methods=["POST"])
    async def _mark_ready(request: Request) -> JSONResponse:  # noqa: ARG001
        from touchtrace.common.phone_profile import is_huawei

        if is_huawei() and not touchtrace.rig.huawei_validated:
            return JSONResponse(
                {"error": "Complete Huawei round-trip validation before marking ready."},
                status_code=409,
            )
        # Fire-and-forget: setup just parked the phone on the home screen
        # (the dark scene that exposes AE failure). become_ready settles
        # the camera FIRST (exposure tune) and
        # flips ready AFTER, so the runtime's status poll can't observe
        # ready on an unsettled camera — without stalling the wizard's
        # finish screen. This only acknowledges the request; setup must
        # poll /api/status because a busy/closed rig can skip readiness.
        asyncio.get_running_loop().run_in_executor(None, touchtrace.become_ready)
        return JSONResponse({"ok": True})
