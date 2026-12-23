"""Tests for dataset bundles (``dataset/bundle.py``, ``mwd-sim bundle``; docs/PHASE4.md,
design 7). The experiment T12 is in ``tests/test_experiments.py``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from mwd_sim.cli import app
from mwd_sim.config import load_scenario
from mwd_sim.dataset import bundle
from mwd_sim.dataset.bundle import BundleSpec, Split, group_splits

from .conftest import SCENARIO_DIR

runner = CliRunner()
BASE = SCENARIO_DIR / "bench_rotary.yaml"
SMALL = {"pattern.rows": 1, "pattern.cols": 2}


def spec(**updates: Any) -> BundleSpec:
    return BundleSpec.model_validate({"name": "demo", "base": str(BASE), "patch": SMALL, **updates})


def test_variants_are_every_combination_in_the_order_of_the_lists() -> None:
    base = load_scenario(BASE)
    assert [v.variant_id for v in bundle.variants_of(spec(), base)] == ["g42-o43-s44"]
    wanted = spec(
        variants={
            "seeds": {"geology": [1, 2], "sensor": [7, 8]},
            "equipment": [{"label": "a"}, {"label": "b", "patch": {"equipment.0.control.rpm": 80}}],
            "logging": [{"label": "d10", "patch": {"logging.depth_interval_m": 0.1}}],
        }
    )
    variants = bundle.variants_of(wanted, base)
    assert [v.variant_id for v in variants[:3]] == [
        "g1-o43-s7-a-d10",
        "g1-o43-s7-b-d10",
        "g1-o43-s8-a-d10",
    ]
    assert len(variants) == 8 and {v.bench for v in variants} == {"g1", "g2"}
    raw = yaml.safe_load(BASE.read_text(encoding="utf-8"))
    cfg = bundle.variant_scenario(wanted, raw, variants[1])
    assert (cfg.seeds.geology, cfg.seeds.operation, cfg.seeds.sensor) == (1, 43, 7)
    assert cfg.equipment[0].control.rpm == 80 and cfg.logging.depth_interval_m == 0.1
    assert (cfg.pattern.rows, cfg.pattern.cols) == (1, 2) and cfg.name == "bench_rotary"
    assert raw["pattern"]["rows"] == 8  # the base is not changed


def test_groups_are_cut_by_the_fractions() -> None:
    groups = [f"g{i}" for i in range(10)]
    found = group_splits(groups, Split())
    assert sorted(found) == sorted(groups)
    counts = pd.Series(found).value_counts().to_dict()
    assert counts == {"train": 7, "val": 2, "test": 1}  # 7, 1.5, 1.5: the tie goes to val
    assert group_splits(groups, Split()) == found
    assert group_splits(groups, Split(seed=1)) != found
    assert set(group_splits(["a"], Split()).values()) == {"train"}
    only = Split(fractions={"test": 1.0})
    assert set(group_splits(groups, only).values()) == {"test"}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"split": {"fractions": {"train": 0.5, "val": 0.2}}}, "they add up to 0.7, not 1"),
        (
            {"split": {"holdout": [{"name": "test", "by": "tool", "values": ["x"]}]}},
            "name of a split",
        ),
        (
            {
                "split": {
                    "holdout": [{"name": "a", "by": "tool", "values": ["x"], "min_fraction": 0.1}]
                }
            },
            "min_fraction is for by: unit",
        ),
        ({"split": {"group_by": "site"}}, "group_by"),
        ({"patch": {"seeds.geology": 3}}, "patch.seeds.geology: seeds and the name"),
        (
            {"variants": {"equipment": [{"label": "a"}, {"label": "a"}]}},
            "labels of variants.equipment repeat",
        ),
        ({"variants": {"seeds": {"geology": []}}}, "geology"),
        ({"variants": {"seeds": {"geology": [1, 1]}}}, "variants.seeds.geology repeat"),
        ({"name": "has space"}, "name"),
    ],
)
def test_specification_errors_name_the_field(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as error:
        spec(**change)
    assert message in str(error.value)


def test_a_variant_that_is_not_a_scenario_stops_the_bundle_before_it_runs(tmp_path: Path) -> None:
    bad = spec(
        variants={
            "equipment": [
                {"label": "ok"},
                {"label": "odd", "patch": {"equipment.0.method": "LASER"}},
            ]
        }
    )
    with pytest.raises(ValueError, match=r"variant g42-o43-s44-odd: .*equipment.0"):
        bundle.build(bad, tmp_path, tmp_path / "out")
    assert not (tmp_path / "out").exists()
    with pytest.raises(ValueError, match="base: scenario file 'nothing.yaml' not found"):
        bundle.build(spec(base="nothing.yaml"), tmp_path, tmp_path / "out")
    with pytest.raises(ValueError, match="equipment.5.tool.id: there is no item 5"):
        bundle.build(spec(patch={"equipment.5.tool.id": "x"}), tmp_path, tmp_path / "out")


def test_cli_bundle(tmp_path: Path) -> None:
    path = tmp_path / "demo.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "name": "demo",
                "base": str(BASE),
                "patch": SMALL,
                "variants": {"seeds": {"geology": [1, 2]}},
                "split": {"fractions": {"train": 0.5, "test": 0.5}},
            }
        )
    )
    out = tmp_path / "bundle"
    result = runner.invoke(app, ["bundle", str(path), "--out", str(out)])
    assert result.exit_code == 0, result.output
    assert "[2/2] g2-o43-s44" in result.output
    assert "holes by split: " in result.output and "train 2" in result.output
    splits = pd.read_csv(out / "splits.csv")
    assert splits["split"].value_counts().to_dict() == {"train": 2, "test": 2}
    written = yaml.safe_load((out / "bundle.yaml").read_text(encoding="utf-8"))
    assert written["split"]["group_by"] == "bench" and written["split"]["seed"] == 0  # defaults
    assert written["variants"]["seeds"]["geology"] == [1, 2]
    checked = runner.invoke(app, ["check", str(out / "runs" / "g1-o43-s44")])
    assert checked.exit_code == 0, checked.output

    # Grouped by hole: the two holes of a bench go to different splits.
    spec_by_hole = yaml.safe_load(path.read_text(encoding="utf-8"))
    spec_by_hole["split"]["group_by"] = "hole"
    path.write_text(yaml.safe_dump(spec_by_hole))
    result = runner.invoke(app, ["bundle", str(path), "--out", str(tmp_path / "by_hole")])
    assert result.exit_code == 0, result.output
    by_hole = pd.read_csv(tmp_path / "by_hole" / "splits.csv")
    assert (by_hole.groupby(["bench", "hole_id"])["split"].nunique() == 1).all()
    assert by_hole["split"].value_counts().to_dict() == {"train": 2, "test": 2}

    path.write_text("name: demo\nbase: x.yaml\nsplit: {group_by: site}\n")
    result = runner.invoke(app, ["bundle", str(path), "--out", str(out)])
    assert result.exit_code == 1 and "split.group_by" in result.output
    result = runner.invoke(app, ["bundle", str(tmp_path / "none.yaml"), "--out", str(out)])
    assert result.exit_code == 1 and "not found" in result.output
