"""A local checklist UI over the calibrated Huawei hardware service."""

import hashlib
import json
import threading
import webbrowser
from pathlib import Path
from typing import Annotated

import typer


def _open_page(url: str) -> None:
    try:
        webbrowser.open(url)
    except (OSError, webbrowser.Error):
        typer.echo(f"请在浏览器打开：{url}")


def _existing_ui_url(
    state_path: Path, requested_port: int, *, expected_instance: str | None = None
) -> str | None:
    """Find the existing UI without querying hardware or starting a task."""
    import httpx

    ports = [] if expected_instance else [requested_port]
    try:
        saved = json.loads(state_path.read_text(encoding="utf-8"))
        port = saved.get("port") if isinstance(saved, dict) else None
        if type(port) is int and 1 <= port <= 65535:
            ports.insert(0, port)
    except (OSError, ValueError):
        pass
    with httpx.Client(trust_env=False, timeout=2) as client:
        for port in dict.fromkeys(ports):
            url = f"http://127.0.0.1:{port}/"
            try:
                response = client.get(url)
                response.raise_for_status()
            except httpx.HTTPError:
                continue
            if (
                expected_instance
                and response.headers.get("x-touchtrace-instance") != expected_instance
            ):
                continue
            if all(
                marker in response.text
                for marker in (
                    'id="startBtn"',
                    'id="bulkText"',
                    "touchtrace-checklist-draft-v1",
                )
            ):
                return url
    return None


class _InstanceHeader:
    """Identify an isolated checklist service without exposing its local path."""

    def __init__(self, app, identity: str):
        self.app = app
        self.identity = identity

    async def __call__(self, scope, receive, send):
        async def identified(message):
            if message["type"] == "http.response.start":
                message = {
                    **message,
                    "headers": [
                        *message.get("headers", []),
                        (b"x-touchtrace-instance", self.identity.encode("ascii")),
                    ],
                }
            await send(message)

        await self.app(scope, receive, identified)


def _instance_identity(directory: Path) -> str:
    return hashlib.sha256(
        str(directory.resolve()).casefold().encode("utf-8")
    ).hexdigest()[:24]


def huawei_agent(
    port: Annotated[
        int, typer.Option(min=1, max=65535, help="Local task UI port.")
    ] = 8059,
    open_browser: Annotated[
        bool, typer.Option("--open/--no-open", help="Open the checklist page.")
    ] = True,
    state_dir: Annotated[
        Path | None,
        typer.Option(
            file_okay=False,
            help="Optional isolated checklist and UI state directory; the phone execution lock remains shared.",
        ),
    ] = None,
) -> None:
    """Edit and execute a list of language tasks, each with its own step budget."""
    import uvicorn

    from touchtrace.common import paths
    from touchtrace.common.logger import write_json_atomic
    from touchtrace.port.locks import FileLockBusy, exclusive_file_lock
    from touchtrace.taskboard.runner import ChecklistRunner
    from touchtrace.taskboard.server import build_app

    url = f"http://127.0.0.1:{port}/"
    directory = state_dir.expanduser().resolve() if state_dir is not None else None
    state_path = (
        directory / "ui.json" if directory else paths.HOME / "huawei-agent-ui.json"
    )
    lock_path = (
        directory / "ui.lock" if directory else paths.HOME / "huawei-agent-ui.lock"
    )
    identity = _instance_identity(directory) if directory else None
    try:
        with exclusive_file_lock(lock_path):
            application = (
                build_app(ChecklistRunner(directory=directory))
                if directory
                else build_app()
            )
            if identity:
                application = _InstanceHeader(application, identity)
            server = uvicorn.Server(
                uvicorn.Config(
                    application,
                    host="127.0.0.1",
                    port=port,
                    log_level="warning",
                    access_log=False,
                )
            )
            typer.echo(f"手机任务清单：{url}")
            typer.echo(
                "每项默认 20 次工具调用；页面打开后不会自动执行。保留硬件服务运行。"
            )
            stopped = threading.Event()

            def open_when_ready():
                while not stopped.wait(0.05):
                    if server.started:
                        _open_page(url)
                        return

            write_json_atomic(
                state_path,
                {"port": port, **({"instance": identity} if identity else {})},
            )
            if open_browser:
                threading.Thread(target=open_when_ready, daemon=True).start()
            try:
                server.run()
            finally:
                stopped.set()
                state_path.unlink(missing_ok=True)
    except FileLockBusy:
        existing = _existing_ui_url(state_path, port, expected_instance=identity)
        if existing is None:
            typer.echo(
                "任务清单服务已在运行或正在启动，暂时未能连接页面。请稍后重新运行此命令。"
            )
            raise typer.Exit(1) from None
        typer.echo(f"任务清单已在运行：{existing}")
        typer.echo(
            "在网页点击「批量粘贴」输入任务，再手动点击「开始清单」。不会自动执行。"
        )
        if open_browser:
            _open_page(existing)
    except (OSError, ValueError) as error:
        typer.echo(f"无法启动任务清单：{error}")
        raise typer.Exit(1) from error
