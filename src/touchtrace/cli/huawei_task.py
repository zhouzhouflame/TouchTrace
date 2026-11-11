"""Give the configured model a task on the live Huawei rig."""

import asyncio
from typing import Annotated

import typer


def huawei_task(
    task: Annotated[
        str | None,
        typer.Argument(
            help="Natural-language task; omit for an interactive task prompt."
        ),
    ] = None,
    max_steps: Annotated[
        int,
        typer.Option(
            min=1, max=100, help="Task step budget, including tool calls and correction attempts."
        ),
    ] = 20,
    observe_only: Annotated[
        bool,
        typer.Option(help="Allow camera observation only; no physical action tools."),
    ] = False,
    standard_swipes: Annotated[
        bool,
        typer.Option(
            help="Keep original xl/xxl origins and speeds instead of full-distance long-swipe mode."
        ),
    ] = False,
) -> None:
    """Execute a language task using the configured model and calibrated Huawei server."""
    from touchtrace.agent.huawei_task import run_task
    from touchtrace.common import paths, runtime_state
    from touchtrace.common.config import model_ref_with_source, url_host
    from touchtrace.port.locks import FileLockBusy, exclusive_file_lock

    live = runtime_state.read_live()
    if not live:
        typer.echo("Keep touchtrace huawei running and finish its calibration first.")
        raise typer.Exit(1)
    host = live.get("host", "127.0.0.1")
    if host in ("0.0.0.0", "::"):
        host = "127.0.0.1"
    base = f"http://{url_host(host)}:{live['port']}"
    try:
        model, _ = model_ref_with_source()
    except RuntimeError as error:
        typer.echo(str(error))
        raise typer.Exit(1) from error
    typer.echo(f"Huawei task runner | {model}")
    typer.echo(
        "Keep the phone unlocked. Do not drive it from Studio during a task. Ctrl+C stops new actions."
    )
    interactive = task is None
    while True:
        if interactive:
            try:
                task = typer.prompt("Task (q to quit)")
            except (EOFError, KeyboardInterrupt):
                return
            if task.strip().lower() in {"q", "quit", "exit"}:
                return
        try:
            with exclusive_file_lock(paths.HOME / "huawei-task.lock"):
                report = asyncio.run(
                    run_task(
                        task or "",
                        model,
                        base,
                        max_steps=max_steps,
                        observe_only=observe_only,
                        long_swipes=not standard_swipes,
                        emit=typer.echo,
                    )
                )
            typer.echo(
                f"\n{report.status}: {report.summary}\nArtifacts: {report.directory}"
            )
            if not interactive:
                raise typer.Exit(0 if report.status == "completed" else 1)
        except FileLockBusy:
            typer.echo("Another Huawei task is running. Wait for it to finish first.")
            if not interactive:
                raise typer.Exit(1)
        except KeyboardInterrupt:
            typer.echo(
                "Stopped. An already-issued action may still finish; inspect the phone before retrying."
            )
            raise typer.Exit(130)
        except ValueError as error:
            typer.echo(str(error))
            if not interactive:
                raise typer.Exit(1) from error
