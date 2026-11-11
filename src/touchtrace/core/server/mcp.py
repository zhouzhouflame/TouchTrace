"""MCPServer instance construction.

Isolated from `touchtrace.core.server.__init__` so the agent-facing
instructions prompt has a single, focused home. The instance is imported
and wired up (tools, routes, singletons) by `touchtrace.core.server.__init__`.

The `instructions` field is delivered to the client at the MCP initialization
handshake — used by external clients (Claude Desktop, OpenClaw, etc.). The
in-tree agent loads the same file directly as a doctrine slot in
`touchtrace/agent/context/TOUCHTRACE.md`, so this file is the single source of truth.
Keep it focused on cross-tool reasoning: mental model, tool-choice
trade-offs, operating loop, coordinate conventions, global safety, and
setup gating. Per-tool mechanics live in `@mcp.tool()` docstrings.

Doctrine `{{token}}`s render here too (`common.doctrine.fill_tokens`,
the same pass the engine's prompt composer runs) — before this, a
token in TOUCHTRACE.md reached external clients as literal braces.
Config is process-constant, so rendering once at import is stable.
"""

from pathlib import Path

from mcp.server.mcpserver import MCPServer

from touchtrace import __version__
from touchtrace.common.doctrine import fill_tokens
from touchtrace.common.text import read_text

_PKG_ROOT = Path(__file__).resolve().parents[2]
_INSTRUCTIONS = fill_tokens(
    "TOUCHTRACE.md", read_text(_PKG_ROOT / "agent" / "context" / "TOUCHTRACE.md")
)


def build_mcp() -> MCPServer:
    """A fresh, unwired MCPServer instance — `app.build_server()` uses this
    so each assembly gets its own instance (tools/routes registered twice
    on one instance would collide)."""
    return MCPServer("touchtrace", instructions=_INSTRUCTIONS, version=__version__)


mcp = build_mcp()
