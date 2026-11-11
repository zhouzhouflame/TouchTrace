"""
TouchTrace MCP Server.

The MCPServer instance lives in `touchtrace.core.server.mcp`; assembly (singletons,
tool/route registration) lives in `touchtrace.core.server.app`. This package
re-exports the public surface — `mcp`, `touchtrace`, `shutdown` — so callers
can keep doing `from touchtrace.core.server import mcp, shutdown`.

Started by touchtrace.main. The server starts instantly without hardware.
Run /setup to connect and calibrate.
"""

from touchtrace.core.server.app import build_apps, touchtrace, shutdown
from touchtrace.core.server.mcp import mcp

__all__ = ["build_apps", "mcp", "touchtrace", "shutdown"]
