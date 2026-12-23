"""The workspace of the server (docs/PHASE4.md, design 2): run directories in contract
form, saved scenarios, comparisons and dataset bundles below one directory.

```
<workspace>/
├─ runs/<run_id>/     simulated runs, runs of manual control and imported logs
├─ scenarios/         scenarios that the user saved (listed with the presets)
├─ compare/<id>.json  strategy comparisons
└─ bundles/<name>/    dataset bundles
```

Every path that comes from outside is resolved first and must lie below the directory
it belongs to; names are plain words (letters, digits, ``.``, ``_``, ``-``).
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import threading
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from mwd_sim.catalog import scenario_files
from mwd_sim.contract.reader import RunData, read_run

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
CACHE_SIZE = 4


class StoreError(ValueError):
    """A name or path that the workspace does not take."""


class NotInStore(LookupError):
    """A run, scenario or comparison that the workspace does not have."""


def check_name(name: str, what: str = "name") -> str:
    """A plain name: no separators, no ``..``, no leading dot."""
    if not isinstance(name, str) or not _NAME.fullmatch(name) or ".." in name:
        raise StoreError(
            f"{what} '{name}' is not valid: use letters, digits, '.', '_' and '-' "
            "(at most 128, starting with a letter or digit)"
        )
    return name


def slug(text: str, default: str = "run") -> str:
    """A name made of the characters that :func:`check_name` takes."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", text).strip("-._")[:64]
    return cleaned if cleaned and ".." not in cleaned else default


def inside(path: Path, parent: Path) -> Path:
    """``path`` resolved, which must lie below ``parent`` (resolved)."""
    resolved, base = path.resolve(), parent.resolve()
    if resolved != base and base not in resolved.parents:
        raise StoreError(f"'{path}' is outside '{parent}'")
    return resolved


@dataclass(frozen=True)
class RunInfo:
    """One line of the run list, read from ``manifest.json`` and the file names."""

    run_id: str
    name: str
    kind: str
    engine: str | None
    holes: int | None
    has_truth: bool
    has_time_log: bool
    created_utc: str | None
    read_only: bool

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _is_run_dir(path: Path) -> bool:
    return (path / "log" / "interval.csv").is_file()


def _count_rows(path: Path) -> int | None:
    if not path.is_file():
        return None
    with path.open("rb") as handle:
        return max(0, sum(1 for _ in handle) - 1)


def run_info(run_id: str, path: Path, read_only: bool) -> RunInfo:
    manifest_path = path / "manifest.json"
    manifest: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
    files = manifest.get("files", {})
    holes = files.get("log/hole.csv", {}).get("rows")
    if holes is None:
        holes = _count_rows(path / "log" / "hole.csv")
    has_truth = (path / "truth").is_dir() and any((path / "truth").iterdir())
    return RunInfo(
        run_id=run_id,
        name=str(manifest.get("scenario", path.name)),
        kind=str(manifest.get("kind", "simulated" if has_truth else "imported")),
        engine=manifest.get("engine"),
        holes=holes,
        has_truth=has_truth,
        has_time_log=(path / "log" / "sample.csv").is_file(),
        created_utc=manifest.get("created_utc"),
        read_only=read_only,
    )


class Workspace:
    """Run directories, scenarios and comparisons below one directory.

    ``extra`` are run directories, or directories that hold run directories, outside
    the workspace: they are listed read-only. ``scenario_dirs`` hold the presets.
    """

    def __init__(
        self,
        root: str | Path,
        extra: list[str | Path] | None = None,
        scenario_dirs: list[str | Path] | None = None,
        cache_size: int = CACHE_SIZE,
    ) -> None:
        self.root = Path(root).resolve()
        self.runs_dir = self.root / "runs"
        self.scenarios_dir = self.root / "scenarios"
        self.compare_dir = self.root / "compare"
        self.bundles_dir = self.root / "bundles"
        for directory in (self.runs_dir, self.scenarios_dir, self.compare_dir, self.bundles_dir):
            directory.mkdir(parents=True, exist_ok=True)
        self.extra = [Path(p).resolve() for p in extra or []]
        self.scenario_dirs = [Path(p).resolve() for p in scenario_dirs or []]
        self._cache: OrderedDict[str, tuple[float, RunData]] = OrderedDict()
        self._cache_size = cache_size
        self._lock = threading.Lock()  # the server reads from several threads

    # ------------------------------------------------------------------- runs

    def _external(self) -> dict[str, Path]:
        """Read-only run directories by their id (the directory name; a name that is
        taken gets ``~2``, ``~3``, ...)."""
        found: dict[str, Path] = {}
        taken = {p.name for p in self.runs_dir.iterdir()} if self.runs_dir.is_dir() else set()
        for base in self.extra:
            candidates = (
                [base] if _is_run_dir(base) else sorted(base.iterdir()) if base.is_dir() else []
            )
            for path in candidates:
                if not path.is_dir() or not _is_run_dir(path):
                    continue
                run_id, n = slug(path.name), 1
                while run_id in taken or run_id in found:
                    n += 1
                    run_id = f"{slug(path.name)}~{n}"
                found[run_id] = path
        return found

    def tmp_dir(self) -> Path:
        """Directory for files in the making (a run before it is complete, a zip
        file on its way out), inside the workspace."""
        path = self.root / ".tmp"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def new_run_id(self, name: str) -> str:
        """``<name>-<YYYYMMDD-HHMMSS>-<4 hex digits>``, not yet taken."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        while True:
            run_id = f"{slug(name)}-{stamp}-{secrets.token_hex(2)}"
            if not (self.runs_dir / run_id).exists():
                return run_id

    def new_run_dir(self, name: str) -> tuple[str, Path]:
        """Id and (not yet created) directory of a new run."""
        run_id = self.new_run_id(name)
        return run_id, self.runs_dir / run_id

    def run_dir(self, run_id: str) -> Path:
        """Directory of a run. An id that is not a plain name, or that leads out of
        the workspace, is refused; an unknown one is not found."""
        external = self._external()
        if run_id in external:
            return external[run_id]
        check_name(run_id, "run_id")
        path = inside(self.runs_dir / run_id, self.runs_dir)
        if not _is_run_dir(path):
            raise NotInStore(f"run '{run_id}' is not in the workspace")
        return path

    def is_read_only(self, run_id: str) -> bool:
        return self.run_dir(run_id).parent != self.runs_dir

    def list_runs(self) -> list[RunInfo]:
        """Runs of the workspace and the read-only ones, newest first."""
        runs = [
            run_info(path.name, path, read_only=False)
            for path in self.runs_dir.iterdir()
            if path.is_dir() and _is_run_dir(path)
        ]
        runs += [
            run_info(run_id, path, read_only=True) for run_id, path in self._external().items()
        ]
        return sorted(runs, key=lambda r: (r.created_utc or "", r.run_id), reverse=True)

    def info(self, run_id: str) -> RunInfo:
        return run_info(run_id, self.run_dir(run_id), self.is_read_only(run_id))

    def read(self, run_id: str) -> RunData:
        """Tables of a run. The last few runs stay in memory; a run whose manifest or
        depth log changed on disk is read again."""
        path = self.run_dir(run_id)
        stamp = max(
            (
                p.stat().st_mtime
                for p in (path / "manifest.json", path / "log" / "interval.csv")
                if p.is_file()
            ),
            default=0.0,
        )
        prediction = path / "prediction"
        if prediction.is_dir():
            stamp = max([stamp, *(p.stat().st_mtime for p in prediction.glob("*.csv"))])
        with self._lock:
            cached = self._cache.get(run_id)
            if cached is not None and cached[0] == stamp:
                self._cache.move_to_end(run_id)
                return cached[1]
        try:
            data = read_run(path)
        except FileNotFoundError:
            # A file that was listed is gone: the run was removed while it was read.
            raise NotInStore(f"run '{run_id}' is not in the workspace") from None
        with self._lock:
            self._cache[run_id] = (stamp, data)
            self._cache.move_to_end(run_id)
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return data

    def delete(self, run_id: str) -> None:
        """Remove a run of the workspace. Read-only runs are not removed."""
        path = self.run_dir(run_id)
        if self.is_read_only(run_id):
            raise StoreError(f"run '{run_id}' is read-only: it is outside the workspace")
        shutil.rmtree(inside(path, self.runs_dir))
        with self._lock:
            self._cache.pop(run_id, None)

    def scenario_text(self, run_id: str) -> str | None:
        """``scenario.yaml`` of a run, or None (an imported log has none)."""
        path = self.run_dir(run_id) / "scenario.yaml"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    # --------------------------------------------------------------- scenarios

    def presets(self) -> list[dict[str, Any]]:
        """Scenario files of the preset directories and of the workspace: name, where
        it comes from and the note of its first comment line."""
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        sources = [(d, "preset") for d in self.scenario_dirs] + [(self.scenarios_dir, "workspace")]
        for directory, source in sources:
            if not directory.is_dir():
                continue
            for path in scenario_files(directory):
                if path.stem in seen:
                    continue
                seen.add(path.stem)
                first = path.read_text(encoding="utf-8").splitlines()[:1]
                note = first[0].lstrip("# ").strip() if first and first[0].startswith("#") else ""
                out.append({"name": path.stem, "source": source, "note": note})
        return out

    def preset_path(self, name: str) -> Path:
        check_name(name, "preset name")
        for directory in [*self.scenario_dirs, self.scenarios_dir]:
            path = directory / f"{name}.yaml"
            if path.is_file():
                return inside(path, directory)
        raise NotInStore(f"preset '{name}' is not known")

    def preset_text(self, name: str) -> str:
        return self.preset_path(name).read_text(encoding="utf-8")

    def save_scenario(self, name: str, text: str) -> Path:
        """Keep a scenario below ``scenarios/`` of the workspace."""
        path = inside(
            self.scenarios_dir / f"{check_name(name, 'scenario name')}.yaml", self.scenarios_dir
        )
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    # ------------------------------------------------------------- comparisons

    def new_compare_id(self, name: str) -> str:
        return self.new_run_id(name).replace("~", "-")

    def save_compare(self, compare_id: str, data: dict[str, Any]) -> Path:
        path = inside(
            self.compare_dir / f"{check_name(compare_id, 'compare id')}.json", self.compare_dir
        )
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        return path

    def read_compare(self, compare_id: str) -> dict[str, Any]:
        path = inside(
            self.compare_dir / f"{check_name(compare_id, 'compare id')}.json", self.compare_dir
        )
        if not path.is_file():
            raise NotInStore(f"comparison '{compare_id}' is not in the workspace")
        return json.loads(path.read_text(encoding="utf-8"))

    def list_compares(self) -> list[str]:
        return sorted((p.stem for p in self.compare_dir.glob("*.json")), reverse=True)


def dump_yaml(data: Any) -> str:
    """YAML text with the keys in their order (rock units are numbered in the order
    of ``geology.units``)."""
    return yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
