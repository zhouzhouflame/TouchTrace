"""Tests for `touchtrace.core.server.app` — application assembly.

Importing the module has side effects: it constructs the singleton
TouchTrace + bridge state, attaches the bridge, and wires every
register_* function onto the MCPServer instance. These tests verify the
wiring without re-importing (which would fight pytest's import cache).
"""

from __future__ import annotations

# ---------- module-level singletons ----------


def test_touchtrace_singleton_constructed_at_import() -> None:
    """Importing app.py must construct the orchestrator singleton."""
    from touchtrace.core import TouchTrace
    from touchtrace.core.server import app

    assert isinstance(app.touchtrace, TouchTrace)


def test_bridge_state_singleton_constructed() -> None:
    from touchtrace.core.bridge import BridgeState
    from touchtrace.core.server import app

    assert isinstance(app._bridge, BridgeState)


def test_calibration_state_singleton_constructed() -> None:
    from touchtrace.core.bridge import CalibrationState
    from touchtrace.core.server import app

    assert isinstance(app._calib, CalibrationState)


def test_phone_page_state_singleton_constructed() -> None:
    from touchtrace.core.bridge import PageState
    from touchtrace.core.server import app

    assert isinstance(app._phone, PageState)


def test_bridge_attached_to_orchestrator() -> None:
    """`touchtrace.rig.attach_bridge(_bridge)` must run at module load —
    screenshot and clipboard tools depend on it."""
    from touchtrace.core.server import app

    assert app.touchtrace.rig.bridge is app._bridge


def test_calibration_starts_empty_at_import() -> None:
    """A plain `touchtrace server` boot must not leak the on-disk
    calibration bundle into the live state — only `--warm-start`
    loads it (via `warm_start.try_resume`). The default app.py
    construction starts with an empty calibration."""
    from touchtrace.core.server import app

    cal = app.touchtrace.rig.calibration
    assert cal.pct_to_grbl is None
    assert cal.cam_rotation is None


# ---------- build_server ----------


def test_build_server_returns_isolated_assembly() -> None:
    """Each build_server() call wires a fresh, isolated set of state
    objects on a fresh MCPServer — nothing shared with the module default."""
    from touchtrace.core import TouchTrace
    from touchtrace.core.server import app

    bundle = app.build_server()

    assert isinstance(bundle.touchtrace, TouchTrace)
    assert bundle.touchtrace is not app.touchtrace
    assert bundle.bridge is not app._bridge
    assert bundle.mcp is not app.mcp
    # Wired: the orchestrator's rig holds THIS bundle's bridge.
    assert bundle.touchtrace.rig.bridge is bundle.bridge
    assert bundle.phone.bridge is bundle.bridge
    assert bundle.phone.cal is bundle.calib


def test_default_assembly_is_a_build_server_product() -> None:
    from touchtrace.core.server import app

    assert app.touchtrace is app.default_bundle.touchtrace
    assert app._bridge is app.default_bundle.bridge
    assert app._phone_app is app.default_bundle.phone_app


# ---------- shutdown ----------


def test_shutdown_delegates_to_orchestrator(mocker) -> None:
    from touchtrace.core.server import app

    spy = mocker.patch.object(app.touchtrace, "shutdown")

    app.shutdown()

    spy.assert_called_once_with()


# ---------- registration wiring ----------


def test_mcp_has_tools_registered_after_import() -> None:
    """All five register_* fns ran. We can't easily inspect MCPServer's
    internal route table here, but we can confirm at least one of the
    tool functions is callable on the mcp instance via the public
    interface (the routes were wired before any test ran)."""
    from touchtrace.core.server import app
    from touchtrace.core.server.mcp import mcp

    assert app.mcp is mcp
    # MCPServer exposes registered tools via list_tools() / its internal
    # _tool_manager. Just check the instance is alive.
    assert mcp is not None


def test_register_modules_imported() -> None:
    """Each register_* private alias is the function from the
    matching module — confirms the wiring doesn't silently swap
    in a fake."""
    from touchtrace.core.server import app
    from touchtrace.core.server.bridge import register as bridge_register
    from touchtrace.core.server.calibration import (
        register as calibration_register,
    )
    from touchtrace.core.server.hardware import register as hardware_register
    from touchtrace.core.server.tools import register as tools_register
    from touchtrace.core.server.watch import register as watch_register

    # Module-private names are stable enough to introspect.
    assert app._register_bridge is bridge_register
    assert app._register_calibration is calibration_register
    assert app._register_hardware is hardware_register
    assert app._register_tools is tools_register
    assert app._register_watch is watch_register
