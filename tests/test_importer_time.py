"""Tests for the import of a time log (``contract/importer.py``, ``table: sample``;
docs/PHASE4.md, work item 12)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError
from typer.testing import CliRunner

from mwd_sim import units
from mwd_sim.cli import app
from mwd_sim.contract.check import check_log, check_run
from mwd_sim.contract.importer import (
    ImportMapping,
    import_csv,
    import_frame,
    load_mapping,
    to_source_frame,
    write_source_csv,
)
from mwd_sim.measurement import quality as q

from .conftest import example

runner = CliRunner()
EXAMPLE_DIR = Path(__file__).resolve().parents[1] / "examples" / "import"
BIT = q.QualityBit

# Field units and the names of a site file. The nominal dimensions are those of the
# configuration of the example run.
TIME_MAPPING: dict[str, Any] = {
    "table": "sample",
    "fixed": {"config_id": "RIG-A"},
    "columns": {
        "hole_id": "Hole",
        "t_s": "Time [s]",
        "md_m": "Depth [m]",
        "state": "State",
        "rod_count": "Rods",
        "p_feed_A": {"source": "Feed [bar]", "scale": 1.0e5},
        "p_feed_B": {"source": "Feed return [bar]", "scale": 1.0e5},
        "p_rot_in": {"source": "Rot [psi]", "scale": units.PA_PER_PSI},
        "p_rot_out": {"source": "Rot return [bar]", "scale": 1.0e5},
        "rpm": "RPM",
        "air_p": {"source": "Air [bar g]", "scale": 1.0e5, "pressure": "gauge"},
    },
    "sample": {"depth_interval_m": 0.05},
    "rig_config": {
        "method": "ROTARY",
        "bit_d_nominal_m": 0.229,
        "feed_area_A_m2": 0.02,
        "feed_area_B_m2": 0.012,
        "feed_ratio": 0.5,
        "feed_eff": 0.9,
        "rot_disp_m3_per_rev": 0.00025,
        "rot_ratio": 13.4,
        "rod_length_m": 10.0,
        "rod_mass_kg_per_m": 80.0,
    },
    "hole": {"plan_theta_deg": 0.0, "plan_length_m": 15.0},
}


def mapping(**updates: Any) -> ImportMapping:
    return ImportMapping.model_validate({**copy.deepcopy(TIME_MAPPING), **updates})


def without(section: str, *names: str) -> dict[str, Any]:
    values = dict(TIME_MAPPING[section])
    for name in names:
        del values[name]
    return {section: values}


@pytest.fixture(scope="module")
def run() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Samples and depth log of the first hole of the time-domain example."""
    log = example("bench_rotary_time").log
    first = log["sample"]["hole_id"].iloc[0]
    return (
        log["sample"][log["sample"]["hole_id"] == first].reset_index(drop=True),
        log["interval"][log["interval"]["hole_id"] == first].reset_index(drop=True),
    )


def series(n: int, **columns: Any) -> pd.DataFrame:
    """A small source: one hole at 1 Hz."""
    return pd.DataFrame(
        {"Hole": "H1", "Time [s]": np.arange(1.0, n + 1.0), **columns},
    )


SMALL: dict[str, Any] = {
    "table": "sample",
    "fixed": {"config_id": "R"},
    "columns": {"hole_id": "Hole", "t_s": "Time [s]", "md_m": "Depth [m]"},
    "sample": {"depth_interval_m": 1.0},
    "rig_config": {"method": "ROTARY"},
}


def small(**updates: Any) -> ImportMapping:
    return ImportMapping.model_validate({**copy.deepcopy(SMALL), **updates})


# -------------------------------------------------------------------- round trip


def test_a_time_log_in_field_units_comes_back(
    run: tuple[pd.DataFrame, pd.DataFrame], tmp_path: Path
) -> None:
    sample, interval = run
    spec = mapping()
    source = write_source_csv(sample, spec, tmp_path / "site.csv")
    header = source.read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("Hole,Time [s],Depth [m],State,Rods,Feed [bar]")
    import_csv(source, spec, tmp_path / "run")
    data, report = check_run(tmp_path / "run")
    assert report.ok and report.findings == ()
    assert not (tmp_path / "run" / "truth").exists()
    manifest = json.loads((tmp_path / "run" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "imported" and manifest["imported_from"]["table"] == "sample"

    # The samples: depth, pressures and speed to six significant digits.
    back = data.log["sample"]
    assert len(back) == len(sample)
    for name in ("md_m", "t_s", "p_feed_A", "p_feed_B", "p_rot_in", "p_rot_out", "rpm", "air_p"):
        np.testing.assert_allclose(back[name], sample[name], rtol=5e-6, atol=1e-9, err_msg=name)
    assert back["seq"].tolist() == list(range(1, len(back) + 1))
    assert (back["state"] == sample["state"]).all()
    # What the importer makes from time and depth is what the logger made.
    np.testing.assert_allclose(back["bottom_m"], sample["bottom_m"], atol=1e-3)
    same = back["quality"].to_numpy() == sample["quality"].to_numpy()
    assert same.mean() > 0.99
    saturated = (sample["quality"].to_numpy() & int(BIT.SATURATED)) != 0
    assert (same | saturated).all()  # the import does not know the sensor ranges

    # The depth log that the importer makes: the rate of every interval within 1 %.
    made = data.log["interval"]
    assert len(made) == len(interval)
    np.testing.assert_allclose(made["from_md_m"], interval["from_md_m"], atol=1e-9)
    np.testing.assert_allclose(made["rop_m_s"], interval["rop_m_s"], rtol=0.01)
    np.testing.assert_allclose(made["new_length_m"], interval["new_length_m"], atol=1e-3)
    np.testing.assert_allclose(made["t_total_s"], interval["t_total_s"], atol=0.11)
    np.testing.assert_allclose(made["p_feed_A"], interval["p_feed_A"], rtol=1e-3)
    assert (made["state_main"] == interval["state_main"]).all()
    assert (made["n_samples"] == interval["n_samples"]).all()

    rig = data.log["rig_config"].iloc[0]
    assert rig["log_mode"] == "time+depth" and rig["time_rate_hz"] == pytest.approx(10.0)
    assert rig["depth_interval_m"] == 0.05 and rig["exports_state"]
    hole = data.log["hole"].iloc[0]
    assert hole["t_end_s"] == pytest.approx(sample["t_s"].max(), rel=1e-5)


def test_derived_channels_need_the_nominal_dimensions(
    run: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    sample, interval = run
    source = to_source_frame(sample, mapping())
    full = import_frame(source, mapping())["interval"]
    drilling = interval["new_length_m"] > 0.04
    # Nominal mechanism without the loss, the drag and the idle torque of the simulator.
    ratio = (full["wob_N"] / interval["wob_N"])[drilling]
    assert 0.95 < ratio.median() < 1.3
    assert full["torque_bit_Nm"][drilling].notna().all()
    # A blank value in a sample leaves the work of its interval blank, as in the run.
    known = interval["se_MPa"].notna()
    assert known.sum() > 100 and full["se_MPa"][known].notna().all()
    assert 0.9 < (full["se_MPa"] / interval["se_MPa"])[known].median() < 1.4
    assert (full["volume_new_m3"] > 0).any()
    assert not (full["quality"] & int(BIT.CALIBRATION_MISSING)).any()

    # Without the rotation drive the torque, its work and the specific energy are blank.
    part = import_frame(source, mapping(**without("rig_config", "rot_ratio")))
    assert part["interval"]["wob_N"][drilling].notna().all()
    for name in ("torque_bit_Nm", "work_rot_J", "se_MPa"):
        assert part["interval"][name].isna().all(), name
    assert not part["rig_config"]["calib_torque"].iloc[0]
    assert (part["interval"]["quality"] & int(BIT.CALIBRATION_MISSING)).all()

    # The weight of the string needs the angle of the hole.
    bare = import_frame(source, mapping(hole={"plan_length_m": 15.0}))
    assert bare["interval"]["wob_N"].isna().all() and bare["interval"]["work_axial_J"].isna().all()
    # Without the bit diameter there is no volume.
    blind = import_frame(source, mapping(**without("rig_config", "bit_d_nominal_m")))
    assert blind["interval"]["volume_new_m3"].isna().all()
    assert blind["interval"]["se_MPa"].isna().all()
    assert check_log(blind).ok


def test_without_a_state_every_sample_may_make_depth(
    run: tuple[pd.DataFrame, pd.DataFrame],
) -> None:
    sample, interval = run
    spec = mapping(**without("columns", "state"))
    log = import_frame(to_source_frame(sample, spec), spec)
    made = log["interval"]
    assert "state_main" not in made.columns and "state" not in log["sample"].columns
    assert not log["rig_config"]["exports_state"].iloc[0]
    assert len(made) == len(interval)
    assert made["new_length_m"].sum() == pytest.approx(15.0, abs=1e-6)
    assert (made["t_valid_s"] <= made["t_total_s"] + 1e-9).all()
    # Drilling time is still found by the advance of the depth.
    assert np.median(np.abs(made["rop_m_s"] / interval["rop_m_s"] - 1.0)) < 0.01
    assert check_log(log).ok


# ----------------------------------------------------------------- small sources


def test_bottom_rate_and_quality_follow_time_and_depth() -> None:
    depth = [-0.2, 0.0, 0.4, 0.8, 0.8, 0.8, 0.8, 1.2, 1.0, 1.6]
    log = import_frame(series(10, **{"Depth [m]": depth}), small())
    sample = log["sample"]
    assert sample["seq"].tolist() == list(range(1, 11))
    assert sample["bottom_m"].tolist() == [0.0, 0.0, 0.4, 0.8, 0.8, 0.8, 0.8, 1.2, 1.2, 1.6]
    np.testing.assert_allclose(
        sample["rop_m_s"], [0, 0, 0.4, 0.4, 0, 0, 0, 0.4, 0, 0.4], atol=1e-12
    )
    # A sample counts as drilling for 1 s after the last advance.
    non_drilling = (sample["quality"] & int(BIT.NON_DRILLING)) != 0
    assert non_drilling.tolist() == [
        True,
        True,
        False,
        False,
        False,
        True,
        True,
        False,
        False,
        False,
    ]
    assert sample["pass_id"].eq(1).all() and sample["mode"].isna().all()

    interval = log["interval"]
    assert interval["from_md_m"].tolist() == [0.0, 1.0] and interval["to_md_m"].tolist() == [
        1.0,
        2.0,
    ]
    np.testing.assert_allclose(interval["new_length_m"], [1.0, 0.6])
    # 0 to 0.8 m in 2 s and 0.2 m of the next 0.4 m: 2.5 s of drilling, 3 s of waiting
    # (one of them inside the hold).
    np.testing.assert_allclose(interval["t_valid_s"], [3.5, 2.5])
    np.testing.assert_allclose(interval["t_total_s"], [5.5, 2.5])
    np.testing.assert_allclose(interval["rop_m_s"], [1.0 / 3.5, 0.6 / 2.5])
    assert interval["wob_N"].isna().all() and interval["e_m"].isna().all()
    for bit in (BIT.TOOL_UNKNOWN, BIT.CALIBRATION_MISSING, BIT.POSITION_UNCERTAIN):
        assert (interval["quality"] & int(bit)).all()
    assert interval["qfrac_non_drilling"].tolist() == pytest.approx([2.0 / 5.5, 0.0])
    hole = log["hole"].iloc[0]
    assert (hole["t_start_s"], hole["t_end_s"], hole["config_id"]) == (1.0, 10.0, "R")
    assert log["rig_config"]["time_rate_hz"].iloc[0] == 1.0
    assert check_log(log).ok


def test_states_passes_and_time_stamps() -> None:
    stamps = pd.date_range("2030-01-01T06:00:00Z", periods=8, freq="2s").strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    source = pd.DataFrame(
        {
            "Hole": "H1",
            "Clock": stamps,
            "Depth [m]": [0.0, 0.5, 1.0, 1.0, 0.2, 0.9, 1.0, 1.5],
            "Status": [
                "Drilling",
                "Drilling",
                "Drilling",
                "STOP",
                "Back in",
                "Back in",
                "DRILL",
                "DRILL",
            ],
            "Pass": [1, 1, 1, 1, 2, 2, 2, 2],
        }
    )
    spec = small(
        columns={
            "hole_id": "Hole",
            "t_utc": "Clock",
            "md_m": "Depth [m]",
            "state": "Status",
            "pass_id": "Pass",
        },
        sample={
            "depth_interval_m": 1.0,
            "valid_hold_s": 0.0,
            "states": {"Drilling": "DRILL", "Back in": "REENTRY"},
        },
    )
    log = import_frame(source, spec)
    sample = log["sample"]
    assert sample["t_s"].tolist() == [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0]
    assert sample["t_utc"].iloc[0] == "2030-01-01T06:00:00Z"
    assert sample["state"].tolist() == ["DRILL"] * 3 + [
        "STOP",
        "REENTRY",
        "REENTRY",
        "DRILL",
        "DRILL",
    ]
    assert sample["bottom_m"].tolist() == [0.0, 0.5, 1.0, 1.0, 1.0, 1.0, 1.0, 1.5]
    reentry = (sample["quality"] & int(BIT.REENTRY)) != 0
    assert reentry.tolist() == [False] * 4 + [True, True, True, False]

    # The stop at 1 m lies at the start of the next interval, as in the logger.
    interval = log["interval"]
    keys = interval[["pass_id", "from_md_m"]].to_numpy().tolist()
    assert keys == [[1, 0.0], [1, 1.0], [2, 0.0], [2, 1.0]]
    np.testing.assert_allclose(interval["new_length_m"], [1.0, 0.0, 0.0, 0.5])
    assert interval["state_main"].tolist() == ["DRILL", "STOP", "REENTRY", "DRILL"]
    # The last row: 2 s inside the old depth, then 2 s of new depth.
    assert interval["qfrac_reentry"].tolist() == [0.0, 0.0, 1.0, 0.5]
    assert check_log(log).ok

    with pytest.raises(
        ValueError, match=r"columns.state: \['Back in', 'Drilling'\] are not states"
    ):
        import_frame(source, small(columns=spec.model_dump()["columns"]))


def test_a_depth_jump_is_taken_out_with_a_step_limit() -> None:
    depth = [0.0, 0.2, 0.4, 5.6, 5.8, 6.0, 1.2, 1.4]  # the sensor is 5 m off for 3 s
    plain = import_frame(series(8, **{"Depth [m]": depth}), small())
    assert plain["sample"]["bottom_m"].max() == 6.0  # nothing is looked for
    assert not (plain["sample"]["quality"] & int(BIT.DEPTH_ERROR)).any()

    limited = small(sample={"depth_interval_m": 1.0, "depth_step_limit_m": 1.0})
    log = import_frame(series(8, **{"Depth [m]": depth}), limited)
    sample = log["sample"]
    np.testing.assert_allclose(
        sample["bottom_m"], [0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.2, 1.4], atol=1e-9
    )
    error = (sample["quality"] & int(BIT.DEPTH_ERROR)) != 0
    assert error.tolist() == [False, False, False, True, True, True, False, False]
    interval = log["interval"]
    assert interval["to_md_m"].max() == 2.0
    assert interval["qfrac_depth_error"].iloc[0] > 0 and interval["quality"].iloc[0] & 2
    assert interval["qfrac_depth_error"].iloc[1] == 0


def test_a_clock_that_goes_back_sets_the_time_bit() -> None:
    source = series(6, **{"Depth [m]": [0.0, 0.3, 0.6, 0.9, 1.2, 1.5]})
    source.loc[3, "Time [s]"] = 2.5
    log = import_frame(source, small())
    assert (log["interval"]["quality"] & int(BIT.TIME_ERROR)).all()
    report = check_log(log)
    assert [finding.check for finding in report.errors] == ["clock_reset"]


# ------------------------------------------------------------------ mapping errors


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (without("columns", "md_m"), "columns.md_m: a time log needs the depth"),
        (without("columns", "t_s"), "columns.t_s or columns.t_utc"),
        ({"sample": None}, "a time log needs 'sample' with depth_interval_m"),
        ({"fixed": {}}, "'config_id' must be given in 'fixed'"),
        ({"depth": {"source": "Depth [m]", "interval_m": 0.1}}, "'depth' is for a depth log"),
        ({"fixed": {"config_id": "R", "seq": 1}}, "fixed.seq: the importer makes it"),
        (
            {"columns": {**TIME_MAPPING["columns"], "wob_N": "WOB"}},
            "columns.wob_N: not a column of the sample table",
        ),
        (
            {"sample": {"depth_interval_m": 0.1, "states": {"Run": "RUNNING"}}},
            "['RUNNING'] are not states of the contract",
        ),
        (
            {"rig_config": {"method": "ROTARY", "depth_interval_m": 0.1}},
            "rig_config.depth_interval_m: the importer sets it for a time log",
        ),
    ],
)
def test_time_mapping_errors_name_the_field(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as error:
        mapping(**change)
    assert message in str(error.value)


def test_a_depth_mapping_takes_no_sample_options() -> None:
    with pytest.raises(ValidationError, match="'sample' is for a time log"):
        ImportMapping.model_validate(
            {
                "fixed": {"config_id": "R"},
                "columns": {"hole_id": "Hole"},
                "depth": {"source": "Depth", "interval_m": 0.1},
                "sample": {"depth_interval_m": 0.1},
                "rig_config": {"method": "TH"},
            }
        )


# --------------------------------------------------------------- example and CLI


def test_the_time_log_example(tmp_path: Path) -> None:
    spec = load_mapping(EXAMPLE_DIR / "mapping_time.yaml")
    assert spec.table == "sample" and spec.sample is not None
    out = tmp_path / "site"
    args = ["import-csv", str(EXAMPLE_DIR / "vendor_time_log.csv"), "--out", str(out)]
    result = runner.invoke(app, [*args, "--mapping", str(EXAMPLE_DIR / "mapping_time.yaml")])
    assert result.exit_code == 0, result.output
    assert "log/sample.csv" in result.output and "log/interval.csv" in result.output
    data, report = check_run(out)
    assert report.ok and report.findings == ()
    sample, interval = data.log["sample"], data.log["interval"]
    assert 1000 < len(sample) < 3000 and sample["hole_id"].nunique() == 1
    assert set(spec.sample.states) == {"Approach", "Collaring", "Drilling"}
    assert {"APPROACH", "COLLAR", "DRILL"} <= set(sample["state"])
    assert "Drilling" not in set(sample["state"])
    assert 1.0e6 < sample["p_feed_A"].median() < 4.0e7  # Pa, not bar
    assert (sample["air_p"].dropna() > units.ATM_PA).all()  # absolute
    assert interval["to_md_m"].max() == pytest.approx(3.0)
    assert interval["new_length_m"].sum() == pytest.approx(3.0, abs=2e-3)
    assert interval["wob_N"].notna().any() and interval["se_MPa"].notna().any()
    assert not (out / "truth").exists()
