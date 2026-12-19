"""Command-line entry point.

Only ``version`` works at this stage. ``run``, ``validate`` and ``presets`` are
implemented in Phase 1 (see docs/PHASE1.md, task T7).
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from mwd_sim import __version__

app = typer.Typer(no_args_is_help=True, add_completion=False, help="MWD log simulator")


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def run(
    scenario: Annotated[Path, typer.Argument(help="Scenario YAML file")],
    out: Annotated[Path, typer.Option("--out", help="Output directory")],
) -> None:
    """Run a scenario and write logs, truth data and plots (not implemented yet)."""
    typer.echo("`run` is not implemented yet. See docs/PHASE1.md.", err=True)
    raise typer.Exit(code=1)
