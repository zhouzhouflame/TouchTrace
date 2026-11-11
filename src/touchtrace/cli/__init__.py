"""TouchTrace command-line interface."""

import logging
from typing import Annotated

import typer

from touchtrace import __version__ as _pkg_version
from touchtrace.cli.auto import auto
from touchtrace.cli.clear import clear
from touchtrace.cli.config import config_app
from touchtrace.cli.debug import debug
from touchtrace.cli.doctor import doctor
from touchtrace.cli.flash import flash
from touchtrace.cli.huawei import huawei
from touchtrace.cli.huawei_agent import huawei_agent
from touchtrace.cli.huawei_camera import huawei_camera
from touchtrace.cli.huawei_task import huawei_task
from touchtrace.cli.logs import logs
from touchtrace.cli.macros import macros_app
from touchtrace.cli.mcp_cmd import mcp
from touchtrace.cli.models import models_app
from touchtrace.cli.now import now
from touchtrace.cli.playbooks import playbooks_app
from touchtrace.cli.prompt import prompt_app
from touchtrace.cli.reset import reset
from touchtrace.cli.server import server
from touchtrace.cli.setup import setup_app
from touchtrace.cli.skills import skills_app
from touchtrace.cli.status import status
from touchtrace.cli.studio import studio
from touchtrace.cli.testdrive import testdrive
from touchtrace.cli.uninstall import uninstall
from touchtrace.cli.update import update
from touchtrace.common.proxy import normalize_proxy_env

app = typer.Typer(
    help=f"TouchTrace {_pkg_version} — let AI agents physically operate a phone.",
    context_settings={"help_option_names": ["-h", "--help"]},
    no_args_is_help=False,
    add_completion=False,
)

app.command()(doctor)
app.command()(server)
app.command()(now)
app.command()(auto)
app.command()(mcp)
app.command()(status)
app.command()(studio)
app.command()(update)
app.command()(flash)
app.command()(huawei)
app.command("huawei-camera")(huawei_camera)
app.command("huawei-task")(huawei_task)
app.command("huawei-agent")(huawei_agent)
app.command()(testdrive)
app.command()(debug)
app.command()(logs)
app.command()(clear)
app.command()(reset)
app.command()(uninstall)

app.add_typer(
    setup_app,
    name="setup",
    help="One-time configuration: hardware, local models.",
)
app.add_typer(
    config_app,
    name="config",
    help="Show or edit the user config file.",
)
app.add_typer(
    models_app,
    name="models",
    help="List, inspect, and switch the active model.",
)
app.add_typer(
    skills_app,
    name="skills",
    help="Install, list, and remove skills from a git-repo source.",
)
app.add_typer(
    macros_app,
    name="macros",
    help="List, check, rehearse, and track gesture macros.",
)
app.add_typer(
    playbooks_app,
    name="playbooks",
    help="Author, validate, rehearse, and step app packs — routes, pages, macros.",
)
app.add_typer(
    prompt_app,
    name="prompt",
    help="Dump the SYSTEM prompt / full LLM request for inspection.",
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"{_pkg_version} (TouchTrace)")
        raise typer.Exit()


@app.callback(invoke_without_command=True)
def _root(
    ctx: typer.Context,
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-v",
            callback=_version_callback,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    # VPN clients export `all_proxy=socks://…`, a scheme httpx rejects —
    # rewrite it, and pin loopback into NO_PROXY, before any command
    # builds an HTTP client.
    normalize_proxy_env()
    # Import-time defaults only keep recovery commands reachable. Never run
    # against them when the user's config is invalid (including bare startup).
    if ctx.invoked_subcommand not in {"config", "doctor", "update", "uninstall"}:
        from touchtrace.cli._format import exit_error
        from touchtrace.common import config

        try:
            config.load()
        except config.ConfigError as e:
            exit_error(f"{e}\nFix with `touchtrace config edit`.")
    from touchtrace.common import paths
    from touchtrace.common.logger import setup_logging

    setup_logging("cli", file_dir=paths.LOG_DIR, file_level=logging.DEBUG, force=False)
    # Bare `touchtrace` (no subcommand) defaults to `touchtrace server`.
    if ctx.invoked_subcommand is None:
        server()


__all__ = ["app"]
