"""Command-line entry point: ``mwd-sim run | check | import-csv | validate | presets |
equipment | version``."""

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
        holes = generate_holes(cfg.pattern, cfg.config_ids)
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
    from mwd_sim.contract.writer import write_run
    from mwd_sim.engine.quasi_static import run_scenario

    cfg = _load(scenario)
    if seed is not None:
        cfg = cfg.with_seed(seed)
    started = time.perf_counter()
    try:
        result = run_scenario(cfg)
        paths = write_run(result, out, plots=False if no_plots else None)
    except (ValueError, NotImplementedError) as error:
        raise _fail(f"{scenario}: {error}") from error
    elapsed = time.perf_counter() - started
    typer.echo(
        f"{cfg.name} (seed {cfg.seed}): {len(result.holes)} holes, "
        f"{len(result.interval)} intervals in {elapsed:.1f} s"
    )
    names = sorted(p.relative_to(out).as_posix() for p in paths.values())
    typer.echo(f"wrote {out}/: " + ", ".join(names))


@app.command()
def check(
    logdir: Annotated[
        Path,
        typer.Argument(help="Run directory or its log/ directory", exists=True, file_okay=False),
    ],
    write: Annotated[
        bool,
        typer.Option("--write", help="Update the quality columns of log/interval.csv"),
    ] = False,
    all_holes: Annotated[
        bool, typer.Option("--all-holes", help="List every hole with findings, not the first 20")
    ] = False,
) -> None:
    """Check a log against the data contract and report the quality bits that the
    measured data decide. Exits with 1 if there are errors."""
    from mwd_sim.contract.check import check_run, write_quality

    try:
        data, report = check_run(logdir)
    except (FileNotFoundError, ValueError) as error:
        raise _fail(f"{logdir}: {error}") from error
    typer.echo(f"check {data.root}")
    typer.echo(report.format(max_holes=None if all_holes else 20))
    if write:
        path = write_quality(data, report)
        if path is not None:
            typer.echo(f"wrote {path} ({report.quality_changed} rows changed)")
    if not report.ok:
        raise typer.Exit(code=1)


@app.command("import-csv")
def import_csv(
    source: Annotated[
        Path, typer.Argument(help="Site CSV with a depth log", exists=True, dir_okay=False)
    ],
    mapping: Annotated[
        Path,
        typer.Option("--mapping", help="Mapping YAML: source columns to channels and units"),
    ],
    out: Annotated[Path, typer.Option("--out", help="Output directory")],
) -> None:
    """Bring a site CSV into the form of the data contract (log/ only)."""
    from mwd_sim.contract import importer

    try:
        if not mapping.is_file():
            raise ValueError(f"mapping file {mapping} not found")
        paths = importer.import_csv(source, importer.load_mapping(mapping), out)
    except ValidationError as error:
        lines = [f"{mapping}: {error.error_count()} invalid field(s)"]
        for item in error.errors():
            location = ".".join(str(part) for part in item["loc"]) or "(mapping)"
            lines.append(f"  {location}: {item['msg']}")
        raise _fail("\n".join(lines)) from error
    except (ValueError, OSError) as error:
        raise _fail(f"{source}: {error}") from error
    names = sorted(p.relative_to(out).as_posix() for p in paths.values())
    typer.echo(f"wrote {out}/: " + ", ".join(names))
    typer.echo(f"next: mwd-sim check {out}")


@app.command()
def validate(scenario: ScenarioArg) -> None:
    """Check a scenario file against the schema without running it."""
    cfg = _load(scenario)
    kinds = ", ".join(f"{e.config_id} ({e.method})" for e in cfg.equipment)
    shape = "x".join(str(n) for n in cfg.geology.grid.shape)
    typer.echo(f"OK {cfg.name}: grid {shape} cells, pattern {cfg.pattern.type}, equipment {kinds}")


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


def _cell(value: float | None, scale: float = 1.0) -> str:
    return "" if value is None else f"{value * scale:.6g}"


def _bound(bound: object, scale: float, unit: str) -> str:
    if bound is None:
        return "-"
    return f"{bound.value * scale:.6g} {unit} ({bound.source})"  # type: ignore[attr-defined]


@app.command()
def equipment(
    profile: Annotated[
        Optional[str],  # noqa: UP045
        typer.Option("--profile", help="Show one profile with its details and motor options"),
    ] = None,
    scenario: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option(
            "--scenario",
            help="Check the limit region of every equipment configuration of a scenario",
            exists=True,
            dir_okay=False,
        ),
    ] = None,
) -> None:
    """List equipment profiles and tools, or check the limit region of a scenario."""
    from mwd_sim import units
    from mwd_sim.equipment.profiles import load_profiles, motor_options_for, profile_names
    from mwd_sim.equipment.tools import load_tools

    to_rpm = units.S_PER_MIN / units.RAD_PER_REV
    if scenario is not None:
        cfg = _load(scenario)
        for rig in cfg.rig_configs():
            limits = rig.limits
            profile_name = rig.profile.profile if rig.profile else "-"
            tool_id = rig.tool.tool_id if rig.tool else "-"
            typer.echo(
                f"{rig.config_id}: {rig.method}, profile {profile_name}, tool {tool_id}, "
                f"bit {rig.bit_d_m * 1e3:.6g} mm"
            )
            typer.echo(f"  feed force  min {_bound(limits.feed_force_min_n, 1e-3, 'kN')}")
            typer.echo(f"              max {_bound(limits.feed_force_max_n, 1e-3, 'kN')}")
            typer.echo(f"  rotation    min {_bound(limits.rot_speed_min_rad_s, to_rpm, 'rpm')}")
            typer.echo(f"              max {_bound(limits.rot_speed_max_rad_s, to_rpm, 'rpm')}")
            typer.echo(f"  torque      max {_bound(limits.torque_max_nm, 1.0, 'N·m')}")
            typer.echo(f"  rot. power  max {_bound(limits.rot_power_max_w, 1e-3, 'kW')}")
            if "rot_speed_rad_s" in rig.control:
                avail = float(limits.torque_avail_nm(rig.control["rot_speed_rad_s"]))
                typer.echo(
                    f"  available torque at {rig.control['rot_speed_rad_s'] * to_rpm:.6g} rpm "
                    f"(eq. H5): {avail:.6g} N·m"
                )
            assumed = sorted(k for k, v in rig.provenance.items() if v["assumed"])
            typer.echo(f"  assumed values: {len(assumed)} ({', '.join(assumed[:4])}, ...)")
        typer.echo(f"OK {cfg.name}: every setpoint is inside its limit region")
        return

    profiles = load_profiles()
    if profile is not None:
        rows = [p for (name, _), p in profiles.items() if name == profile]
        if not rows:
            raise _fail(f"unknown profile '{profile}'; known: {', '.join(profile_names())}")
        for row in rows:
            typer.echo(f"{row.profile} [{row.method}]  source: {row.source}")
            typer.echo(
                f"  hole diameter   {row.hole_d_range_m[0] * 1e3:.6g} to "
                f"{row.hole_d_range_m[1] * 1e3:.6g} mm"
            )
            for label, value, unit in (
                ("feed / pull-down", _cell(row.feed_force_max_n, 1e-3), "kN"),
                ("rotation speed", _cell(row.rot_speed_max_rad_s, to_rpm), "rpm"),
                ("torque", _cell(row.torque_max_nm), "N·m"),
                ("impact power", _cell(row.impact_power_w, 1e-3), "kW"),
                ("impact frequency", _cell(row.impact_freq_hz), "Hz"),
                ("impact pressure", _cell(row.impact_pressure_max_pa, 1e-5), "bar"),
                ("air flow", _cell(row.air_flow_m3_s, 60.0), "m3/min"),
                ("air pressure", _cell(row.air_pressure_pa, 1e-5), "bar"),
            ):
                typer.echo(f"  {label:<17}{value + ' ' + unit if value else '(not published)'}")
            for detail in row.details.values():
                typer.echo(
                    f"  + {detail.item}: {detail.value:.6g} {detail.unit}  [{detail.source}]"
                    + (f"  {detail.notes}" if detail.notes else "")
                )
            if row.notes:
                typer.echo(f"  note: {row.notes}")
        for motor in motor_options_for(profile).values():
            typer.echo(
                f"  motor option {motor.motor}: {motor.torque_max_nm:.6g} N·m at "
                f"{motor.torque_ref_pa * 1e-5:.6g} bar, "
                f"max {motor.rot_speed_max_rad_s * to_rpm:.6g} rpm  [{motor.source}]"
            )
        return

    typer.echo("profile\tmethod\thole_mm\tfeed_kN\trpm_max\ttorque_Nm\timpact_kW\tsource")
    for row in profiles.values():
        hole = f"{row.hole_d_range_m[0] * 1e3:.6g}-{row.hole_d_range_m[1] * 1e3:.6g}"
        typer.echo(
            "\t".join(
                [
                    row.profile,
                    row.method,
                    hole,
                    _cell(row.feed_force_max_n, 1e-3),
                    _cell(row.rot_speed_max_rad_s, to_rpm),
                    _cell(row.torque_max_nm),
                    _cell(row.impact_power_w, 1e-3),
                    row.source,
                ]
            )
        )
    typer.echo("")
    typer.echo("tool\tkind\tsize_mm\twob_kN\trpm\tsource")
    for tool in load_tools().values():
        size = f"{tool.size_range_m[0] * 1e3:.6g}-{tool.size_range_m[1] * 1e3:.6g}"
        wob = (
            ""
            if tool.wob_range_n is None
            else f"{tool.wob_range_n[0] * 1e-3:.6g}-{tool.wob_range_n[1] * 1e-3:.6g}"
        )
        rpm = (
            ""
            if tool.rot_speed_range_rad_s is None
            else f"{tool.rot_speed_range_rad_s[0] * to_rpm:.6g}-"
            f"{tool.rot_speed_range_rad_s[1] * to_rpm:.6g}"
        )
        typer.echo("\t".join([tool.tool_id, tool.kind, size, wob, rpm, tool.source]))
