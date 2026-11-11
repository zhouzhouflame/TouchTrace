"""Open camera maintenance on the existing Huawei service, without reconnecting."""

import json
import webbrowser
from typing import Annotated

import httpx
import typer


def huawei_camera(
    camera_index: Annotated[
        int | None,
        typer.Option(min=0, max=63, help="Override the preview camera index."),
    ] = None,
) -> None:
    """Open camera preview and a short camera-only calibration flow."""
    from touchtrace.common import paths, runtime_state
    from touchtrace.common.config import url_host

    live = runtime_state.read_live()
    if not live:
        typer.echo(
            "Keep touchtrace huawei running first. This command does not restart it."
        )
        raise typer.Exit(1)
    host = live.get("host", "127.0.0.1")
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    base = f"http://{url_host(host)}:{live['port']}"
    try:
        response = httpx.get(base + "/api/status", timeout=5, trust_env=False)
        response.raise_for_status()
        status = response.json()
        if status.get("phone_capabilities", {}).get(
            "profile"
        ) != "huawei" or not status.get("camera"):
            raise ValueError("Connect a camera in the Huawei setup first.")
    except (httpx.HTTPError, ValueError) as error:
        typer.echo(str(error))
        raise typer.Exit(1) from error
    if camera_index is None:
        camera_index = status.get("camera_index")
        if type(camera_index) is not int or camera_index < 0:
            try:
                saved = json.loads(
                    (paths.HOME / "calibration" / "huawei" / "bundle.json").read_text(
                        encoding="utf-8"
                    )
                )
                camera_index = saved.get("cam_index")
            except (OSError, ValueError):
                camera_index = 0
        if type(camera_index) is not int or camera_index < 0:
            camera_index = 0
    url = f"{base}/setup-huawei?camera=1&camera_index={camera_index}"
    typer.echo(f"Camera adjustment: {url}")
    typer.echo("The current hardware service and arm calibration stay connected.")
    try:
        webbrowser.open(url)
    except (OSError, webbrowser.Error):
        typer.echo("Open the URL above in your browser.")
