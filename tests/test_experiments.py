"""Virtual experiments of docs/SCENARIOS.md that the quasi-static engine covers in
Phase 2: T01, T02, T03, T05 and T09 (different booms). One scenario file and one test
group per experiment. Results are judged on the truth side. T12, the dataset bundle of
Phase 4, is at the end: its file is a bundle specification, not a scenario."""

from __future__ import annotations

from functools import cache
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mwd_sim import units
from mwd_sim.config import load_scenario
from mwd_sim.contract.check import check_log
from mwd_sim.engine.quasi_static import RunResult, run_scenario

from .conftest import SCENARIO_DIR
from .test_experiments_time import TIME_EXPERIMENTS

EXPERIMENT_DIR = SCENARIO_DIR / "experiments"
EXPERIMENTS = (
    "T01_attitude",
    "T02_rod_joints",
    "T03_breaking_resistance",
    "T05_tool_change",
    "T09_two_booms",
)
GOLDEN_T03 = Path(__file__).parent / "data" / "kit_v1" / "synthetic_T03.csv"
KEY = ["hole_id", "pass_id", "from_md_m", "to_md_m"]
ROCK_TRUTH = ["unit_id", "unit_name", "ucs_MPa", "abrasivity", "fracture_index", "void_frac"]


@cache
def experiment(name: str) -> RunResult:
    return run_scenario(load_scenario(EXPERIMENT_DIR / f"{name}.yaml"))


def view(result: RunResult) -> pd.DataFrame:
    """Depth log and truth side by side."""
    return result.interval.merge(result.interval_truth, on=KEY, validate="one_to_one")


def by_hole(frame: pd.DataFrame, hole_id: str) -> pd.DataFrame:
    return frame[frame["hole_id"] == hole_id].reset_index(drop=True)


# -------------------------------------------------------------------------- common


def test_every_experiment_has_a_scenario_file() -> None:
    files = sorted(path.stem for path in EXPERIMENT_DIR.glob("*.yaml"))
    assert files == sorted(EXPERIMENTS + TIME_EXPERIMENTS)


@pytest.mark.parametrize("name", EXPERIMENTS)
def test_experiment_output_passes_the_checker(name: str) -> None:
    result = experiment(name)
    assert result.scenario.name == name
    assert result.scenario.interaction.model == "kit_v1"
    report = check_log(result.log)
    assert [f for f in report.findings if f.severity == "error"] == []


@pytest.mark.parametrize("name", EXPERIMENTS)
def test_experiment_is_reproducible(name: str) -> None:
    first = experiment(name)
    again = run_scenario(load_scenario(EXPERIMENT_DIR / f"{name}.yaml"))
    for table, frame in first.log.items():
        assert frame.equals(again.log[table]), table
    for table, frame in first.truth.items():
        assert frame.equals(again.truth[table]), table


# ----------------------------------------------------------------------------- T01


def test_t01_bit_force_follows_the_attitude() -> None:
    truth = experiment("T01_attitude").interval_truth
    wob = {hole: by_hole(truth, hole)["wob_true_N"] for hole in ("DOWN", "LEVEL", "UP")}
    for hole, expected_kn in (("DOWN", 17.34), ("LEVEL", 15.38), ("UP", 13.42)):
        assert wob[hole].nunique() == 1
        assert wob[hole].iloc[0] / 1e3 == pytest.approx(expected_kn, abs=0.005)
    m_eff_kg = 4.0 * 47.5 + 10.0
    difference = wob["DOWN"].iloc[0] - wob["UP"].iloc[0]
    assert difference == pytest.approx(2.0 * m_eff_kg * units.G_M_S2)
    assert difference / 1e3 == pytest.approx(3.92, abs=0.005)


def test_t01_measured_feed_pressure_is_the_same() -> None:
    result = experiment("T01_attitude")
    log = result.interval
    for channel in ("p_feed_A", "p_feed_B"):
        assert log[channel].nunique() == 1, channel
    assert log["p_feed_A"].iloc[0] == pytest.approx(100e5)
    # The derived bit force uses the attitude of the hole: it follows the true one.
    both = view(result)
    assert both["wob_N"].to_numpy() == pytest.approx(both["wob_true_N"].to_numpy())
    # More force on the bit: more of each blow is absorbed, and the hole is faster.
    rate = {hole: by_hole(both, hole)["rop_true_m_s"].iloc[0] for hole in ("DOWN", "LEVEL", "UP")}
    assert rate["DOWN"] > rate["LEVEL"] > rate["UP"] > 0


# ----------------------------------------------------------------------------- T02


def test_t02_top_hammer_loses_energy_at_every_joint() -> None:
    result = experiment("T02_rod_joints")
    truth = by_hole(result.interval_truth, "TH1")
    rods = by_hole(result.interval, "TH1")["rod_count"]
    assert rods.unique().tolist() == [1, 2, 3, 4]
    # 300 J at the hammer, contact efficiency 0.9, 0.94 per joint (eq. W2).
    for count in (1, 2, 3, 4):
        e_abs = truth.loc[rods == count, "e_abs_J"]
        assert e_abs.to_numpy() == pytest.approx(300.0 * 0.9 * 0.94 ** (count - 1))
    steps = truth["e_abs_J"].diff().dropna()
    assert (steps <= 0).all()
    assert (steps < 0).sum() == 3
    assert truth.loc[steps[steps < 0].index, "from_md_m"].tolist() == pytest.approx(
        [6.0, 12.0, 18.0]
    )
    # The rate falls with every step in homogeneous rock.
    rate = truth.groupby(rods.to_numpy())["rop_true_m_s"].mean()
    assert (np.diff(rate) < 0).all()


def test_t02_joints_are_not_geology() -> None:
    result = experiment("T02_rod_joints")
    events = result.truth["event_truth"]
    assert set(events["type"]) == {"rod_joint_loss"}
    assert events["hole_id"].unique().tolist() == ["TH1"]
    assert events["md_start_m"].tolist() == pytest.approx([6.0, 12.0, 18.0])
    assert events["magnitude"].tolist() == pytest.approx([0.94, 0.94**2, 0.94**3])
    assert result.interval_truth["unit_name"].unique().tolist() == ["rock"]


def test_t02_connections_are_events_with_their_pause() -> None:
    result = experiment("T02_rod_joints")
    events = result.log["event"]
    for hole_id in ("TH1", "DTH1"):
        changes = events[(events["hole_id"] == hole_id) & (events["type"] == "rod_change")]
        assert changes["md_start_m"].tolist() == pytest.approx([6.0, 12.0, 18.0])
        assert (changes["t_end_s"] - changes["t_start_s"]).to_numpy() == pytest.approx(45.0)
        # The pauses are outside the drilling time: the hole takes the time of its
        # intervals plus the three connections.
        hole = result.log["hole"].set_index("hole_id").loc[hole_id]
        truth = by_hole(result.interval_truth, hole_id)
        drilling_s = (0.05 / truth["rop_true_m_s"]).sum()
        assert hole["t_end_s"] - hole["t_start_s"] == pytest.approx(drilling_s + 3 * 45.0)


def test_t02_dth_has_no_steps() -> None:
    result = experiment("T02_rod_joints")
    truth = by_hole(result.interval_truth, "DTH1")
    assert by_hole(result.interval, "DTH1")["rod_count"].max() == 4
    assert truth["eta_transfer"].to_numpy() == pytest.approx(1.0)
    assert truth["e_abs_J"].to_numpy() == pytest.approx(truth["e_abs_J"].iloc[0])
    assert truth["rop_true_m_s"].to_numpy() == pytest.approx(truth["rop_true_m_s"].iloc[0])


# ----------------------------------------------------------------------------- T03


def test_t03_matches_the_reference_file() -> None:
    result = experiment("T03_breaking_resistance")
    golden = pd.read_csv(GOLDEN_T03, encoding="utf-8-sig")
    log, truth = result.interval, result.interval_truth
    assert len(log) == len(golden) == 240
    assert log["from_md_m"].to_numpy() == pytest.approx(golden["from_m"].to_numpy(), abs=1e-9)
    assert log["to_md_m"].to_numpy() == pytest.approx(golden["to_m"].to_numpy(), abs=1e-9)
    rop_m_min = units.m_per_s_to_m_per_min(log["rop_m_s"].to_numpy())
    assert np.abs(rop_m_min - golden["rop_m_min"].to_numpy()).max() < 1e-6
    assert truth["eta_wear"].to_numpy() == pytest.approx(golden["truth_wear_eff"].to_numpy())
    assert (truth["s_break_MPa"] / 200.0).to_numpy() == pytest.approx(
        golden["truth_rock_ratio"].to_numpy()
    )


def test_t03_only_the_breaking_resistance_changes() -> None:
    result = experiment("T03_breaking_resistance")
    truth = result.interval_truth
    assert truth["e_abs_J"].to_numpy() == pytest.approx(110.0)
    assert truth["e_threshold_J"].to_numpy() == pytest.approx(10.0)
    assert result.interval["freq_hz"].to_numpy() == pytest.approx(93.0)
    assert truth["eta_transfer"].to_numpy() == pytest.approx(1.0)
    assert truth["eta_contact"].to_numpy() == pytest.approx(1.0)
    assert (truth["wear_w"] == 0).all()
    layer = (truth["from_md_m"] >= 8.0 - 1e-9) & (truth["to_md_m"] <= 10.0 + 1e-9)
    assert truth.loc[layer, "s_break_MPa"].to_numpy() == pytest.approx(400.0)
    assert truth.loc[~layer, "s_break_MPa"].to_numpy() == pytest.approx(200.0)
    assert truth.loc[layer, "unit_name"].unique().tolist() == ["strong"]
    # The other rock properties are the same in both units.
    for column in ("ucs_MPa", "abrasivity", "fracture_index"):
        assert truth[column].nunique() == 1, column
    events = result.truth["event_truth"]
    assert events["type"].tolist() == ["unit_boundary", "unit_boundary"]
    assert events["md_start_m"].tolist() == pytest.approx([8.0, 10.0])


def test_t03_two_causes_give_the_same_log_and_different_truth() -> None:
    both = view(experiment("T03_breaking_resistance"))
    rock = both[(both["from_md_m"] >= 8.0 - 1e-9) & (both["to_md_m"] <= 10.0 + 1e-9)]
    tool = both[(both["from_md_m"] >= 11.0 - 1e-9) & (both["to_md_m"] <= 12.0 + 1e-9)]
    plain = both[both["to_md_m"] <= 8.0 + 1e-9]
    assert len(rock) == 40 and len(tool) == 20
    rate = rock["rop_m_s"].iloc[0]
    assert rock["rop_m_s"].to_numpy() == pytest.approx(rate)
    assert tool["rop_m_s"].to_numpy() == pytest.approx(rate)
    assert rate == pytest.approx(0.5 * plain["rop_m_s"].iloc[0])
    # Truth: the rock changed in one range, the tool in the other.
    assert rock["s_break_MPa"].to_numpy() == pytest.approx(400.0)
    assert rock["eta_wear"].to_numpy() == pytest.approx(1.0)
    assert tool["s_break_MPa"].to_numpy() == pytest.approx(200.0)
    assert tool["eta_wear"].to_numpy() == pytest.approx(0.5)


# ----------------------------------------------------------------------------- T05


def test_t05_wear_only_grows_and_starts_at_zero_after_the_change() -> None:
    result = experiment("T05_tool_change")
    both = view(result)
    runs = result.log["tool_run"]
    assert runs["run_id"].tolist() == ["T05-A-B01", "T05-A-B02"]
    assert runs["hole_first"].tolist() == ["P1a", "P3b"]
    assert runs["hole_last"].tolist() == ["P3a", "P1b"]
    assert runs["change_reason"].iloc[0] == "worn"
    for run_id, rows in both.groupby("run_id", sort=False):
        wear = rows["wear_w"].to_numpy()
        assert (np.diff(wear) > 0).all(), run_id
        assert 0 < wear[0] < 1e-3  # mean of the first interval of a new bit
        assert (np.diff(rows["eta_wear"].to_numpy()) < 0).all()
    tool = result.truth["tool_truth"].set_index("run_id")
    last = both.groupby("run_id", sort=False)["wear_w"].last()
    assert (tool["wear_w_end"] > last).all()
    assert (tool["wear_w_end"] > 0.3).all()
    changes = result.log["event"]
    changes = changes[changes["type"] == "bit_change"]
    assert changes["hole_id"].tolist() == ["P3a", "P1b"]


def test_t05_rock_truth_is_the_same_before_and_after_the_change() -> None:
    result = experiment("T05_tool_change")
    both = view(result)
    for before, after in (("P1a", "P1b"), ("P2a", "P2b"), ("P3a", "P3b")):
        a, b = by_hole(both, before), by_hole(both, after)
        assert a["run_id"].iloc[0] != b["run_id"].iloc[0]
        for column in ("e_m", "n_m", "u_m"):
            assert a[column].equals(b[column])
        for column in ROCK_TRUTH:
            assert a[column].equals(b[column]), column
        assert a["ucs_MPa"].nunique() > 10  # the field is not uniform
    # Same place, worn bit against new bit: the measured rate differs.
    worn, new = by_hole(both, "P3a"), by_hole(both, "P3b")
    assert (worn["rop_m_s"] < new["rop_m_s"]).all()
    assert (worn["eta_wear"] < new["eta_wear"]).all()


# ----------------------------------------------------------------------------- T09


def test_t09_same_rock_for_both_configurations() -> None:
    result = experiment("T09_two_booms")
    both = view(result)
    assert result.log["rig_config"]["config_id"].tolist() == ["J1-B1", "J1-B2"]
    assert result.log["rig_config"]["boom_id"].tolist() == ["B1", "B2"]
    for first, second in (("A1", "B1"), ("A2", "B2")):
        a, b = by_hole(both, first), by_hole(both, second)
        assert a["config_id"].iloc[0] == "J1-B1" and b["config_id"].iloc[0] == "J1-B2"
        for column in ("e_m", "n_m", "u_m"):
            assert a[column].equals(b[column])
        for column in ROCK_TRUTH:
            assert a[column].equals(b[column]), column
        assert a["unit_name"].nunique() == 2


def test_t09_measured_values_differ_by_configuration() -> None:
    both = view(experiment("T09_two_booms"))
    a, b = by_hole(both, "A1"), by_hole(both, "B1")
    for channel in ("rop_m_s", "p_perc", "p_feed_A", "rpm", "freq_hz", "p_rot_in"):
        assert not np.allclose(a[channel], b[channel]), channel
    # The second boom loses more along the rods than its nominal value says.
    assert (b["eta_transfer"].iloc[1:] < a["eta_transfer"].iloc[1:]).all()
    # Its rotation pressure sensor reads low: the derived torque is below the true one.
    assert a["torque_bit_Nm"].to_numpy() == pytest.approx(a["torque_bit_true_Nm"].to_numpy())
    assert (b["torque_bit_Nm"] < b["torque_bit_true_Nm"]).all()
    assert b["p_rot_in"].to_numpy() == pytest.approx(
        0.95 * (b["torque_bit_true_Nm"] / a["torque_bit_true_Nm"] * (a["p_rot_in"] - 5e5) + 5e5)
    )


# ----------------------------------------------------------------------------- T12

T12_SPEC = SCENARIO_DIR / "bundles" / "T12_holdout.yaml"
T12_TOOL = "RR_200-229_X60S60"  # the withheld tool
T12_UNIT, T12_SHARE = "soft", 0.05  # the withheld rock unit


def build_t12(out: Path, **split: object) -> pd.DataFrame:
    from mwd_sim.dataset import bundle

    spec = bundle.load_spec(T12_SPEC)
    if split:
        spec = spec.model_copy(update={"split": spec.split.model_copy(update=split)})
    paths = bundle.build(spec, T12_SPEC.parent, out)
    return pd.read_csv(paths["splits"], keep_default_na=False)


@pytest.fixture(scope="module")
def t12(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, pd.DataFrame]:
    out = tmp_path_factory.mktemp("t12") / "bundle"
    return out, build_t12(out)


def t12_holes(root: Path) -> pd.DataFrame:
    """Tool and share of the withheld unit of every hole, read from the runs."""
    from mwd_sim.contract.reader import read_run

    rows = []
    for run_dir in sorted((root / "runs").iterdir()):
        data = read_run(run_dir)
        rig = data.log["rig_config"]
        tools = dict(zip(rig["config_id"], rig["bit_type"], strict=True))
        truth = data.truth["interval_truth"]
        length = truth["to_md_m"] - truth["from_md_m"]
        soft = length.where(truth["unit_name"] == T12_UNIT, 0.0).groupby(truth["hole_id"]).sum()
        total = length.groupby(truth["hole_id"]).sum()
        for hole in data.log["hole"].itertuples():
            rows.append(
                {
                    "variant_id": run_dir.name,
                    "hole_id": hole.hole_id,
                    "bit_type": tools[hole.config_id],
                    "share": float(soft[hole.hole_id] / total[hole.hole_id]),
                    "intervals": int((data.log["interval"]["hole_id"] == hole.hole_id).sum()),
                }
            )
    return pd.DataFrame(rows)


def test_t12_layout_two_tools_three_benches(t12: tuple[Path, pd.DataFrame]) -> None:
    root, splits = t12
    assert sorted(p.name for p in root.iterdir()) == [
        "bundle.yaml",
        "runs",
        "splits.csv",
        "variants.csv",
    ]
    variants = pd.read_csv(root / "variants.csv")
    assert variants["variant_id"].tolist() == sorted(p.name for p in (root / "runs").iterdir())
    assert sorted(variants["seed_geology"].unique()) == [11, 12, 13]
    assert sorted(variants["equipment"].unique()) == ["tool_a", "tool_b"]
    assert list(splits.columns) == ["variant_id", "hole_id", "site", "bench", "split", "reason"]
    assert set(splits["site"]) == {"bench_rotary"} and set(splits["bench"]) == {"g11", "g12", "g13"}
    # splits.csv is made with truth data: it is not on the measured side of a run.
    assert not list(root.glob("runs/*/log/splits.csv"))
    for run_dir in (root / "runs").iterdir():
        assert (run_dir / "log" / "interval.csv").is_file()
        assert (run_dir / "truth" / "interval_truth.csv").is_file()
        assert (run_dir / "scenario.yaml").is_file()


def test_t12_a_hole_and_a_bench_are_in_one_split(t12: tuple[Path, pd.DataFrame]) -> None:
    root, splits = t12
    holes = t12_holes(root)
    # Every hole of every run is listed once: its intervals cannot be in two splits.
    assert not splits.duplicated(["variant_id", "hole_id"]).any()
    merged = holes.merge(splits, on=["variant_id", "hole_id"], how="outer", indicator=True)
    assert (merged["_merge"] == "both").all() and (merged["intervals"] > 0).all()
    # group_by: bench - what is left of a bench after the holdouts is in one split.
    kept = splits[splits["split"].isin(["train", "val", "test"])]
    assert (kept.groupby("bench")["split"].nunique() == 1).all()
    assert sorted(kept.groupby("bench")["split"].first()) == ["test", "train", "val"]


def test_t12_withheld_tool_and_rock_are_only_in_their_own_splits(
    t12: tuple[Path, pd.DataFrame],
) -> None:
    root, splits = t12
    merged = t12_holes(root).merge(splits, on=["variant_id", "hole_id"])
    assert set(merged["split"]) == {"train", "val", "test", "ood_tool", "ood_rock"}
    other_tool = merged["bit_type"] == "X60/S60"
    in_soft = merged["share"] > T12_SHARE
    kept = merged["split"].isin(["train", "val", "test"])
    assert kept.sum() > 0
    assert not (kept & other_tool).any() and not (kept & in_soft).any()
    assert other_tool[merged["split"] == "ood_tool"].all()
    rock = merged["split"] == "ood_rock"
    assert in_soft[rock].all() and not other_tool[rock].any()
    assert (merged["split"] == "ood_tool").sum() == other_tool.sum()
    assert (merged.loc[merged["split"] == "ood_tool", "reason"] == f"tool {T12_TOOL}").all()
    assert merged.loc[rock, "reason"].str.match(r"unit soft 0\.\d{4}$").all()
    assert (merged.loc[kept, "reason"] == "").all()


def test_t12_the_same_specification_gives_the_same_bundle(
    t12: tuple[Path, pd.DataFrame], tmp_path: Path
) -> None:
    root, _ = t12
    build_t12(tmp_path / "again")
    files = sorted(p.relative_to(root) for p in root.rglob("*.csv"))
    assert len(files) > 6 * 5 and Path("splits.csv") in files
    for name in files:
        assert (tmp_path / "again" / name).read_bytes() == (root / name).read_bytes(), name
    assert (tmp_path / "again" / "bundle.yaml").read_bytes() == (root / "bundle.yaml").read_bytes()


def test_t12_grouping_by_hole_keeps_a_hole_together_across_variants(
    t12: tuple[Path, pd.DataFrame],
) -> None:
    from mwd_sim.dataset import bundle

    # The holes of the bundle, split again by hole with nothing set aside. (The split is
    # assigned from the list of holes; the runs are not needed a second time.)
    holes = t12[1][["variant_id", "hole_id", "site", "bench"]]
    by_hole = bundle.load_spec(T12_SPEC).split.model_copy(
        update={"group_by": "hole", "holdout": []}
    )
    splits = bundle.assign_splits(holes, by_hole)
    assert set(splits["split"]) == {"train", "val", "test"}
    # The same hole of the same bench, drilled with either tool, is in one split.
    assert (splits.groupby(["bench", "hole_id"])["split"].nunique() == 1).all()
    assert (splits.groupby("bench")["split"].nunique() > 1).all()
    counts = splits.drop_duplicates(["bench", "hole_id"])["split"].value_counts()
    assert counts.to_dict() == {"train": 12, "val": 12, "test": 12}
    # Another seed shuffles the groups another way.
    other = bundle.assign_splits(holes, by_hole.model_copy(update={"seed": 5}))
    assert other["split"].tolist() != splits["split"].tolist()
