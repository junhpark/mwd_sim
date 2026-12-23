"""Dataset bundles (docs/PHASE4.md, design 7; experiment T12 of docs/SCENARIOS.md).

A bundle runs one scenario several times, with other seeds, other equipment and
other logging settings, and writes a list that says to which split each hole belongs::

    <bundle>/
    ├─ bundle.yaml          the specification with its defaults filled in
    ├─ variants.csv         variant_id, seeds, names of the variants
    ├─ splits.csv           variant_id, hole_id, site, bench, split, reason
    └─ runs/<variant_id>/   a run directory of the data contract

The hierarchy is site → bench (round) → hole: the site is the base scenario, a bench
is one geology seed. All intervals of a hole are in one split, and so are all holes
of a group (the same hole, or the same bench, in every variant). Holes with a
withheld tool, or that pass a withheld rock unit, are set aside under the name of
their ``holdout`` entry. The unit of a hole comes from the truth data, so
``splits.csv`` is truth-side: it lies beside the runs, not inside a ``log/``.

The same specification makes the same bundle.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import numpy as np
import pandas as pd
import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    StringConstraints,
    ValidationError,
    model_validator,
)

from mwd_sim.config import Scenario
from mwd_sim.report.compare import apply_changes

SPLITS = ("train", "val", "test")
# What a patch leaves alone: the seeds are an axis of their own.
_NOT_PATCHED = ("seed", "seeds", "schema_version", "name")

Name = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")]
SeedList = Annotated[list[NonNegativeInt], Field(min_length=1)]
Fraction = Annotated[float, Field(ge=0.0, le=1.0)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _check_patch(patch: dict[str, Any], where: str) -> None:
    for path in patch:
        if path.split(".", 1)[0] in _NOT_PATCHED:
            raise ValueError(f"{where}.{path}: seeds and the name are not set by a patch")


def _unique(values: list[Any], what: str) -> None:
    repeated = sorted({str(v) for v in values if values.count(v) > 1})
    if repeated:
        raise ValueError(f"{what} repeat: {repeated}")


class Patch(_Model):
    """A named change of the scenario: dotted paths as in ``report/compare.py``."""

    label: Name
    patch: dict[str, Any] = {}

    @model_validator(mode="after")
    def _check(self) -> Patch:
        _check_patch(self.patch, "patch")
        return self


class SeedLists(_Model):
    """Seeds to run. A list that is left out keeps the seed of the base scenario."""

    geology: SeedList | None = None
    operation: SeedList | None = None
    sensor: SeedList | None = None

    @model_validator(mode="after")
    def _check(self) -> SeedLists:
        for name in ("geology", "operation", "sensor"):
            _unique(getattr(self, name) or [], f"variants.seeds.{name}")
        return self


class Variants(_Model):
    seeds: SeedLists = SeedLists()
    equipment: list[Patch] = []
    logging: list[Patch] = []

    @model_validator(mode="after")
    def _check(self) -> Variants:
        for name in ("equipment", "logging"):
            _unique([item.label for item in getattr(self, name)], f"labels of variants.{name}")
        return self


class Holdout(_Model):
    """Holes to set aside. ``by: tool`` names tools of the configurations (or the
    label of an equipment variant); ``by: unit`` names rock units, and a hole counts
    if more than ``min_fraction`` of its length lies in them."""

    name: Name
    by: Literal["tool", "unit"]
    values: Annotated[list[str], Field(min_length=1)]
    min_fraction: Fraction = 0.0

    @model_validator(mode="after")
    def _check(self) -> Holdout:
        if self.name in SPLITS:
            raise ValueError(f"name: '{self.name}' is the name of a split")
        if self.by == "tool" and self.min_fraction:
            raise ValueError("min_fraction is for by: unit")
        return self


class Split(_Model):
    group_by: Literal["hole", "bench"] = "bench"
    fractions: dict[Literal["train", "val", "test"], Fraction] = {
        "train": 0.7,
        "val": 0.15,
        "test": 0.15,
    }
    holdout: list[Holdout] = []
    seed: NonNegativeInt = 0

    @model_validator(mode="after")
    def _check(self) -> Split:
        total = sum(self.fractions.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"fractions: they add up to {total:g}, not 1")
        _unique([item.name for item in self.holdout], "names of holdout")
        return self


class BundleSpec(_Model):
    name: Name
    base: str  # path of the base scenario: beside the specification, or from where it is run
    patch: dict[str, Any] = {}  # changes of the base scenario in every variant
    variants: Variants = Variants()
    split: Split = Split()

    @model_validator(mode="after")
    def _check(self) -> BundleSpec:
        _check_patch(self.patch, "patch")
        return self


def load_spec(path: str | Path) -> BundleSpec:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: the bundle specification must be a YAML mapping")
    return BundleSpec.model_validate(data)


def base_path(spec: BundleSpec, spec_dir: str | Path) -> Path:
    """The base scenario: beside the specification first, then from the current
    directory."""
    for candidate in (Path(spec_dir) / spec.base, Path(spec.base)):
        if candidate.is_file():
            return candidate
    raise ValueError(f"base: scenario file '{spec.base}' not found")


# -------------------------------------------------------------------- variants


@dataclass(frozen=True)
class Variant:
    variant_id: str
    seed_geology: int
    seed_operation: int
    seed_sensor: int
    equipment: str | None
    logging: str | None

    @property
    def bench(self) -> str:
        """One bench (round) per geology seed."""
        return f"g{self.seed_geology}"


def variants_of(spec: BundleSpec, base: Scenario) -> list[Variant]:
    """Every combination of seeds, equipment and logging, in the order of the lists."""
    seeds, wanted = base.seeds, spec.variants.seeds
    geology = wanted.geology or [seeds.geology]
    operation = wanted.operation or [seeds.geology if seeds.operation is None else seeds.operation]
    sensor = wanted.sensor or [seeds.geology if seeds.sensor is None else seeds.sensor]
    equipment = [item.label for item in spec.variants.equipment] or [None]
    logging = [item.label for item in spec.variants.logging] or [None]
    out = []
    for g, o, s, e, lg in itertools.product(geology, operation, sensor, equipment, logging):
        parts = [f"g{g}", f"o{o}", f"s{s}", *(label for label in (e, lg) if label is not None)]
        out.append(Variant("-".join(parts), g, o, s, e, lg))
    return out


def variant_scenario(spec: BundleSpec, raw: dict[str, Any], variant: Variant) -> Scenario:
    """The base scenario with the patches and the seeds of a variant."""
    changed = apply_changes(raw, spec.patch)
    for axis, label in (("equipment", variant.equipment), ("logging", variant.logging)):
        if label is None:
            continue
        item = next(p for p in getattr(spec.variants, axis) if p.label == label)
        changed = apply_changes(changed, item.patch)
    changed.pop("seed", None)
    changed["seeds"] = {
        "geology": variant.seed_geology,
        "operation": variant.seed_operation,
        "sensor": variant.seed_sensor,
    }
    try:
        return Scenario.model_validate(changed)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise ValueError(
            f"variant {variant.variant_id}: {error.error_count()} invalid field(s), "
            f"first {where}: {first['msg']}"
        ) from None


# ---------------------------------------------------------------------- splits


def hole_table(variant: Variant, cfg: Scenario, result: Any) -> pd.DataFrame:
    """One row per hole of a run: where it belongs, its tool, and the share of its
    length in each rock unit (from the truth data)."""
    tools = {entry.config_id: entry.tool.id for entry in cfg.equipment}
    hole = result.log["hole"]
    truth = result.interval_truth.drop_duplicates(["hole_id", "from_md_m", "to_md_m"])
    length = (truth["to_md_m"] - truth["from_md_m"]).to_numpy(dtype=float)
    by_unit = (
        pd.DataFrame({"hole_id": truth["hole_id"], "unit": truth["unit_name"], "m": length})
        .groupby(["hole_id", "unit"], sort=False)["m"]
        .sum()
    )
    total = by_unit.groupby(level="hole_id", sort=False).sum()
    shares: dict[str, dict[str, float]] = {}
    for (hole_id, unit), metres in by_unit.items():
        whole = float(total[hole_id])
        shares.setdefault(hole_id, {})[str(unit)] = float(metres) / whole if whole > 0 else 0.0
    return pd.DataFrame(
        {
            "variant_id": variant.variant_id,
            "hole_id": hole["hole_id"].to_numpy(),
            "site": cfg.name,
            "bench": variant.bench,
            "tool": hole["config_id"].map(tools).to_numpy(),
            "equipment": variant.equipment,
            "units": [shares.get(hole_id, {}) for hole_id in hole["hole_id"]],
        }
    )


def group_splits(groups: list[str], split: Split) -> dict[str, str]:
    """Split of each group. The groups are shuffled with the seed and cut by the
    fractions; the counts are rounded by largest remainder, train first on a tie."""
    order = list(dict.fromkeys(groups))
    rng = np.random.default_rng(split.seed)
    shuffled = [order[i] for i in rng.permutation(len(order))]
    exact = [split.fractions.get(name, 0.0) * len(order) for name in SPLITS]
    counts = [int(value) for value in exact]
    by_remainder = sorted(range(len(SPLITS)), key=lambda i: (counts[i] - exact[i], i))
    for i in by_remainder[: len(order) - sum(counts)]:
        counts[i] += 1
    out: dict[str, str] = {}
    start = 0
    for name, count in zip(SPLITS, counts, strict=True):
        for group in shuffled[start : start + count]:
            out[group] = name
        start += count
    return out


def _held_out(row: Any, holdout: list[Holdout]) -> tuple[str, str] | None:
    """Name and reason of the first holdout entry that takes the hole."""
    for entry in holdout:
        if entry.by == "tool":
            for value in (row.tool, row.equipment):
                if value is not None and value in entry.values:
                    return entry.name, f"tool {value}"
        else:
            share = sum(row.units.get(unit, 0.0) for unit in entry.values)
            if share > entry.min_fraction:
                return entry.name, f"unit {'+'.join(entry.values)} {share:.4f}"
    return None


def assign_splits(holes: pd.DataFrame, split: Split) -> pd.DataFrame:
    """``splits.csv``: one row per hole of every variant."""
    if split.group_by == "bench":
        group = holes["bench"].astype(str)
    else:
        group = holes["bench"].astype(str) + "/" + holes["hole_id"].astype(str)
    of_group = group_splits(group.tolist(), split)
    names, reasons = [], []
    for row, key in zip(holes.itertuples(index=False), group, strict=True):
        held = _held_out(row, split.holdout)
        names.append(of_group[key] if held is None else held[0])
        reasons.append(None if held is None else held[1])
    out = holes[["variant_id", "hole_id", "site", "bench"]].copy()
    out["split"] = names
    out["reason"] = reasons
    return out


# ----------------------------------------------------------------------- build


def _write_csv(frame: pd.DataFrame, path: Path) -> Path:
    frame.to_csv(path, index=False, lineterminator="\n", encoding="utf-8")
    return path


def build(
    spec: BundleSpec,
    spec_dir: str | Path,
    out_dir: str | Path,
    progress: Callable[[int, int, str], None] | None = None,
) -> dict[str, Path]:
    """Run every variant and write the bundle below ``out_dir``. Returns the paths of
    ``bundle.yaml``, ``variants.csv``, ``splits.csv`` and ``runs``."""
    from mwd_sim.contract.writer import write_run
    from mwd_sim.engine import run_scenario

    raw = yaml.safe_load(base_path(spec, spec_dir).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"base: '{spec.base}' is not a scenario")
    try:
        base = Scenario.model_validate(raw)
    except ValidationError as error:
        raise ValueError(
            f"base: '{spec.base}' has {error.error_count()} invalid field(s)"
        ) from None
    variants = variants_of(spec, base)
    # Every variant is checked before the first one runs.
    scenarios = [variant_scenario(spec, copy.deepcopy(raw), variant) for variant in variants]

    out = Path(out_dir)
    runs = out / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    tables = []
    for i, (variant, cfg) in enumerate(zip(variants, scenarios, strict=True)):
        if progress is not None:
            progress(i, len(variants), variant.variant_id)
        result = run_scenario(cfg)
        write_run(result, runs / variant.variant_id, plots=False)
        tables.append(hole_table(variant, cfg, result))
    if progress is not None:
        progress(len(variants), len(variants), "")
    holes = pd.concat(tables, ignore_index=True)

    spec_path = out / "bundle.yaml"
    spec_path.write_text(
        yaml.safe_dump(spec.model_dump(mode="json"), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    listed = pd.DataFrame(
        [
            {
                "variant_id": v.variant_id,
                "seed_geology": v.seed_geology,
                "seed_operation": v.seed_operation,
                "seed_sensor": v.seed_sensor,
                "equipment": v.equipment,
                "logging": v.logging,
            }
            for v in variants
        ]
    )
    return {
        "bundle": spec_path,
        "variants": _write_csv(listed, out / "variants.csv"),
        "splits": _write_csv(assign_splits(holes, spec.split), out / "splits.csv"),
        "runs": runs,
    }
