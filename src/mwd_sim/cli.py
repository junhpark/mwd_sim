"""Command-line entry point: ``mwd-sim run | validate | presets | version``."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Annotated, Optional

import typer
from pydantic import ValidationError

from mwd_sim import __version__
from mwd_sim.config import Scenario, load_scenario

app = typer.Typer(no_args_is_help=True, add_completion=False, help="MWD log simulator")

ScenarioArg = Annotated[
    Path,
    typer.Argument(help="Scenario YAML file", exists=True, dir_okay=False, readable=True),
]


def _fail(message: str) -> typer.Exit:
    typer.echo(message, err=True)
    return typer.Exit(code=1)


def _load(path: Path) -> Scenario:
    """Load a scenario and check that its holes fit in the rock grid."""
    from mwd_sim.drilling.pattern import check_holes_in_grid, generate_holes

    try:
        cfg = load_scenario(path)
        holes = generate_holes(cfg.pattern, [rig.id for rig in cfg.rigs])
        check_holes_in_grid(holes, cfg.geology.grid)
    except ValidationError as error:
        lines = [f"{path}: {error.error_count()} invalid field(s)"]
        for item in error.errors():
            location = ".".join(str(part) for part in item["loc"]) or "(scenario)"
            lines.append(f"  {location}: {item['msg']}")
        raise _fail("\n".join(lines)) from error
    except ValueError as error:
        raise _fail(f"{path}: {error}") from error
    return cfg


def _scenario_dir(directory: Path | None) -> Path | None:
    candidates = (
        [directory]
        if directory
        else [
            Path.cwd() / "scenarios",
            Path(__file__).resolve().parents[2] / "scenarios",
        ]
    )
    return next((c for c in candidates if c is not None and c.is_dir()), None)


@app.command()
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.command()
def run(
    scenario: ScenarioArg,
    out: Annotated[Path, typer.Option("--out", help="Output directory")],
    # typer needs Optional[...] here: older releases reject "int | None" on Python 3.10.
    seed: Annotated[
        Optional[int],  # noqa: UP045
        typer.Option("--seed", min=0, help="Override the scenario seed"),
    ] = None,
    no_plots: Annotated[
        bool, typer.Option("--no-plots", help="Skip the plots even if the scenario asks for them")
    ] = False,
) -> None:
    """Run a scenario and write logs, truth data and plots."""
    from mwd_sim.drilling.simulate import run_scenario
    from mwd_sim.io.export import write_outputs

    cfg = _load(scenario)
    if seed is not None:
        cfg = cfg.model_copy(update={"seed": seed})
    started = time.perf_counter()
    try:
        result = run_scenario(cfg)
        paths = write_outputs(result, out, plots=False if no_plots else None)
    except ValueError as error:
        raise _fail(f"{scenario}: {error}") from error
    elapsed = time.perf_counter() - started
    typer.echo(
        f"{cfg.name} (seed {cfg.seed}): {len(result.holes)} holes, {len(result.mwd)} records "
        f"in {elapsed:.1f} s"
    )
    typer.echo(f"wrote {out}/: " + ", ".join(sorted(p.name for p in paths.values())))


@app.command()
def validate(scenario: ScenarioArg) -> None:
    """Check a scenario file against the schema without running it."""
    cfg = _load(scenario)
    kinds = ", ".join(f"{rig.id} ({rig.kind})" for rig in cfg.rigs)
    shape = "x".join(str(n) for n in cfg.geology.grid.shape)
    typer.echo(f"OK {cfg.name}: grid {shape} cells, pattern {cfg.pattern.type}, rigs {kinds}")


@app.command()
def presets(
    directory: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--dir", help="Directory with scenario YAML files"),
    ] = None,
) -> None:
    """List the example scenarios in scenarios/."""
    found = _scenario_dir(directory)
    if found is None:
        raise _fail("no scenarios directory found; pass one with --dir")
    files = sorted(found.glob("*.yaml"))
    if not files:
        raise _fail(f"no scenario files in {found}")
    for path in files:
        first = path.read_text(encoding="utf-8").splitlines()[:1]
        note = first[0].lstrip("# ").strip() if first and first[0].startswith("#") else ""
        typer.echo(f"{path.stem}\t{path}\t{note}".rstrip())
