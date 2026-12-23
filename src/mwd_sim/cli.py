"""Command-line entry point: ``mwd-sim run | check | import-csv | bundle | serve |
validate | presets | equipment | version``."""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Optional

import typer
from pydantic import ValidationError

from mwd_sim import __version__
from mwd_sim.config import Scenario, load_scenario

if TYPE_CHECKING:
    from mwd_sim.store import Workspace

app = typer.Typer(no_args_is_help=True, add_completion=False, help="MWD log simulator")

ScenarioArg = Annotated[
    Path,
    typer.Argument(help="Scenario YAML file", exists=True, dir_okay=False, readable=True),
]


def _fail(message: str) -> typer.Exit:
    typer.echo(message, err=True)
    return typer.Exit(code=1)


def _load(path: Path) -> Scenario:
    """Load a scenario and check its holes: they fit in the rock grid, and the actions,
    commands and injections name holes of the pattern."""
    from mwd_sim.engine.run import plan_holes

    try:
        cfg = load_scenario(path)
        plan_holes(cfg)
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
def bundle(
    spec: Annotated[Path, typer.Argument(help="Bundle specification (YAML)", show_default=False)],
    out: Annotated[Path, typer.Option("--out", help="Output directory of the bundle")],
) -> None:
    """Run the variants of a scenario and write the runs with a list of splits."""
    from pydantic import ValidationError

    from mwd_sim.dataset import bundle as bundles

    try:
        if not spec.is_file():
            raise ValueError(f"bundle specification {spec} not found")
        loaded = bundles.load_spec(spec)
    except ValidationError as error:
        lines = [f"{spec}: {error.error_count()} invalid field(s)"]
        for item in error.errors():
            location = ".".join(str(part) for part in item["loc"]) or "(bundle)"
            lines.append(f"  {location}: {item['msg']}")
        raise _fail("\n".join(lines)) from None
    except (ValueError, OSError) as error:
        raise _fail(str(error)) from None

    def progress(done: int, total: int, name: str) -> None:
        if name:
            typer.echo(f"  [{done + 1}/{total}] {name}")

    started = time.perf_counter()
    try:
        paths = bundles.build(loaded, spec.parent, out, progress)
    except (ValueError, OSError) as error:
        raise _fail(str(error)) from None
    counts = _split_counts(paths["splits"])
    typer.echo(f"wrote {out}/: bundle.yaml, variants.csv, splits.csv, runs/")
    typer.echo("holes by split: " + ", ".join(f"{name} {n}" for name, n in counts.items()))
    typer.echo(f"done in {time.perf_counter() - started:.1f} s")


def _split_counts(path: Path) -> dict[str, int]:
    """Number of holes of each split in a ``splits.csv``, in the order of the file."""
    import csv

    counts: dict[str, int] = {}
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            counts[row["split"]] = counts.get(row["split"], 0) + 1
    return counts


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
    from mwd_sim.engine import run_scenario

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
    from mwd_sim.catalog import scenario_files

    files = scenario_files(found)
    if not files:
        raise _fail(f"no scenario files in {found}")
    for path in files:
        first = path.read_text(encoding="utf-8").splitlines()[:1]
        note = first[0].lstrip("# ").strip() if first and first[0].startswith("#") else ""
        typer.echo(f"{path.stem}\t{path}\t{note}".rstrip())


def _run_examples(store: Workspace, preset_dir: Path) -> None:
    """Run every preset scenario that has no run of its name in the workspace yet."""
    from mwd_sim.api.common import write_new_run
    from mwd_sim.catalog import scenario_files
    from mwd_sim.engine import run_scenario

    have = {info.name for info in store.list_runs()}
    for path in scenario_files(preset_dir):
        cfg = _load(path)
        if cfg.name in have:
            continue
        typer.echo(f"running the example {cfg.name} ...")
        write_new_run(store, cfg.name, run_scenario(cfg))


# What the built UI is made from, relative to web/. A change to any of them after the
# last build makes ``--build`` build again.
UI_SOURCES = ("src", "index.html", "package.json", "package-lock.json", "vite.config.ts")


def _newest(paths: list[Path]) -> float:
    """The latest modification time under the given files and directories (0 if none)."""
    newest = 0.0
    for path in paths:
        files = [path] if path.is_file() else path.rglob("*") if path.is_dir() else []
        for file in files:
            if file.is_file():
                newest = max(newest, file.stat().st_mtime)
    return newest


def ui_build_reason(web_dir: Path, static_dir: Path) -> str | None:
    """Why the web UI has to be built: there is no build, or a source of it is newer
    than the build. None if the build is up to date."""
    built = static_dir / "index.html"
    if not built.is_file():
        return f"there is no build in {static_dir}"
    if _newest([web_dir / name for name in UI_SOURCES]) > built.stat().st_mtime:
        return "the sources are newer than the build"
    return None


def _build_ui(web_dir: Path) -> None:
    """Build the web UI (``npm run build`` in ``web/``; ``npm ci`` first when the
    installed packages are missing or older than the package files)."""
    import shutil
    import subprocess

    npm = shutil.which("npm")
    if npm is None:
        raise _fail("--build needs Node.js (npm) on the PATH")
    if not (web_dir / "package.json").is_file():
        raise _fail(
            f"--build: {web_dir} has no package.json (run from a checkout of the repository)"
        )
    installed = web_dir / "node_modules" / ".package-lock.json"
    packages = _newest([web_dir / "package.json", web_dir / "package-lock.json"])
    steps = [["run", "build"]]
    if not installed.is_file() or packages > installed.stat().st_mtime:
        steps.insert(0, ["ci"])
    for args in steps:
        shown = "npm " + " ".join(args)
        typer.echo(f"$ {shown}  (in {web_dir})")
        if subprocess.run([npm, *args], cwd=web_dir, check=False).returncode != 0:
            raise _fail(f"--build: '{shown}' failed")


@app.command()
def serve(
    dirs: Annotated[
        Optional[list[Path]],  # noqa: UP045
        typer.Argument(help="Run directories, or directories of them, to list read-only"),
    ] = None,
    workspace: Annotated[
        Path, typer.Option("--workspace", help="Workspace directory (runs, scenarios, compare)")
    ] = Path("workspace"),
    host: Annotated[str, typer.Option("--host", help="Address to bind to")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", min=1, max=65535)] = 8000,
    scenarios: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--scenarios", help="Directory with preset scenarios"),
    ] = None,
    static: Annotated[
        Optional[Path],  # noqa: UP045
        typer.Option("--static", help="Directory with the built web UI (default: web/dist)"),
    ] = None,
    build: Annotated[
        bool,
        typer.Option("--build", help="Build the web UI first if it is missing or out of date"),
    ] = False,
    open_browser: Annotated[
        bool, typer.Option("--open", help="Open the UI in the browser")
    ] = False,
    examples: Annotated[
        bool,
        typer.Option("--examples", help="Run the preset scenarios that the workspace lacks"),
    ] = False,
) -> None:
    """Serve the web UI and its API for a workspace on this computer."""
    try:
        import uvicorn

        from mwd_sim.api.app import create_app, default_static_dir
    except ImportError as error:
        raise _fail(
            f"mwd-sim serve needs the web packages ({error.name} is missing). Install them with:\n"
            '  pip install "mwd-sim[web]"      (from a checkout: pip install -e ".[web]")'
        ) from error
    from mwd_sim.store import Workspace

    for path in dirs or []:
        if not path.is_dir():
            raise _fail(f"{path}: not a directory")
    static_dir = static or default_static_dir()
    if build:
        reason = ui_build_reason(static_dir.parent, static_dir)
        if reason is not None:
            typer.echo(f"building the web UI: {reason}")
            _build_ui(static_dir.parent)
    preset_dir = _scenario_dir(scenarios)
    if scenarios is not None and preset_dir is None:
        raise _fail(f"{scenarios}: not a directory")
    store = Workspace(
        workspace,
        extra=list(dirs or []),
        scenario_dirs=[preset_dir] if preset_dir else [],
    )
    if examples and preset_dir is not None:
        _run_examples(store, preset_dir)
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{port}/"
    typer.echo(f"workspace {store.root} ({len(store.list_runs())} runs)")
    if not (static_dir / "index.html").is_file():
        typer.echo(f"no web UI in {static_dir}: the API runs alone (build it with --build)")
    if host not in ("127.0.0.1", "localhost", "::1"):
        typer.echo("warning: the server has no authentication; it is open to whoever reaches it")
    typer.echo(f"serving on {url}")
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(create_app(store, static_dir), host=host, port=port, log_level="warning")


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
