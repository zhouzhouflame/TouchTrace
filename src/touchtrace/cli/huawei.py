"""Huawei/HarmonyOS hardware calibration, without the iOS agent runtime."""

import os
import subprocess
import sys
from typing import Annotated

import typer

from touchtrace.common.config import CONFIG


def huawei(
    port: Annotated[int, typer.Option(min=1, max=65534)] = CONFIG.server.port,
) -> None:
    """Replace the hardware service and open Huawei's calibration wizard."""
    # Select the profile before importing hardware/calibration modules: some
    # resolve their bundle/cache paths at import time. Keep model keys shared.
    env = {**os.environ, "TOUCHTRACE_PHONE_PROFILE": "huawei"}
    command = [
        sys.executable,
        "-c",
        "from touchtrace.cli import app; app()",
        "server",
        "--replace",
        "--no-runtime",
        "--port",
        str(port),
    ]
    try:
        result = subprocess.call(command, env=env)
    except KeyboardInterrupt:
        return
    raise typer.Exit(code=result)
