"""Tests for the CSV importer (``contract/importer.py``, ``mwd-sim import-csv``)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import yaml
from pydantic import ValidationError
from typer.testing import CliRunner

from mwd_sim import units
from mwd_sim.cli import app
from mwd_sim.config import Scenario
from mwd_sim.contract import tables
from mwd_sim.contract.check import check_log, check_run
from mwd_sim.contract.importer import (
    ImportMapping,
    import_csv,
    import_frame,
    load_mapping,
    to_source_frame,
    write_source_csv,
)
from mwd_sim.contract.reader import read_run
from mwd_sim.engine.quasi_static import run_scenario
from mwd_sim.measurement import quality as q

runner = CliRunner()
EXAMPLE_DIR = Path(__file__).resolve().parents[1] / "examples" / "import"

FIELD_MAPPING: dict[str, Any] = {
    "fixed": {"pass_id": 1},
    "columns": {
        "hole_id": "Hole",
        "config_id": "Rig",
        "from_md_m": "From [m]",
        "to_md_m": "To [m]",
        "new_length_m": "Drilled [m]",
        "rop_m_s": {"source": "ROP [m/min]", "scale": 1.0 / 60.0},
        "p_feed_A": {"source": "Feed [bar]", "scale": 1.0e5},
        "p_feed_B": {"source": "Feed return [MPa]", "scale": 1.0e6},
        "p_rot_in": {"source": "Rot [psi]", "scale": units.PA_PER_PSI},
        "rpm": "RPM",
        "air_p": {"source": "Air [bar g]", "scale": 1.0e5, "pressure": "gauge"},
        "wob_N": {"source": "WOB [kN]", "scale": 1.0e3},
    },
    "rig_config": {"method": "ROTARY", "bit_d_nominal_m": 0.251, "calib_wob": True},
}


def mapping(**updates: Any) -> ImportMapping:
    return ImportMapping.model_validate({**FIELD_MAPPING, **updates})


@pytest.fixture(scope="module")
def interval() -> pd.DataFrame:
    from .conftest import load_raw

    raw = load_raw("bench_rotary.yaml")
    raw["pattern"].update({"rows": 1, "cols": 3})
    return run_scenario(Scenario.model_validate(raw)).interval


# -------------------------------------------------------------------- round trip


def test_field_unit_csv_round_trip(interval: pd.DataFrame, tmp_path: Path) -> None:
    source = write_source_csv(interval, mapping(), tmp_path / "site.csv")
    header = source.read_text(encoding="utf-8").splitlines()[0]
    assert header.startswith("Hole,Rig,From [m],To [m],Drilled [m],ROP [m/min],Feed [bar]")
    field = pd.read_csv(source)
    assert field["Feed [bar]"].median() == pytest.approx(interval["p_feed_A"].median() / 1e5)
    assert field["Air [bar g]"].median() < 5.0  # gauge pressure in bar

    paths = import_csv(source, mapping(), tmp_path / "imported")
    assert {p.relative_to(tmp_path / "imported").as_posix() for p in paths.values()} == {
        "log/rig_config.csv", "log/hole.csv", "log/interval.csv", "manifest.json",
    }  # fmt: skip
    imported = read_run(tmp_path / "imported").log["interval"]
    assert len(imported) == len(interval)
    assert tables.validate("interval", imported) == []
    for name in ("hole_id", "config_id", "pass_id"):
        assert imported[name].tolist() == interval[name].tolist()
    for name in FIELD_MAPPING["columns"]:
        if name in ("hole_id", "config_id"):
            continue
        assert np.allclose(imported[name], interval[name], rtol=1e-5, equal_nan=True), name
        assert imported[name].isna().tolist() == interval[name].isna().tolist()
    # Columns that the source does not have stay blank.
    for name in ("run_id", "e_m", "t_valid_s", "torque_bit_Nm", "se_MPa", "n_samples"):
        assert name not in imported.columns or imported[name].isna().all()
    assert "p_rot_out" not in imported.columns


def test_inverse_mapping_is_exact_before_rounding(interval: pd.DataFrame) -> None:
    source = to_source_frame(interval, mapping())
    back = import_frame(source, mapping())["interval"]
    for name in ("rop_m_s", "p_feed_A", "p_rot_in", "air_p", "wob_N"):
        assert np.allclose(back[name], interval[name], rtol=1e-12, equal_nan=True)
    assert source["Air [bar g]"].to_numpy() == pytest.approx(
        ((interval["air_p"] - units.ATM_PA) / 1e5).to_numpy(), nan_ok=True
    )


@pytest.mark.parametrize("position, before", [("start", 0.0), ("centre", 0.5), ("end", 1.0)])
def test_single_depth_column(interval: pd.DataFrame, position: str, before: float) -> None:
    raw = {
        "fixed": {"config_id": "X"},
        "columns": {"hole_id": "Hole", "rpm": "RPM"},
        "depth": {"source": "Depth [ft]", "scale": 0.3048, "position": position, "interval_m": 0.1},
        "rig_config": {"method": "ROTARY"},
    }
    spec = ImportMapping.model_validate(raw)
    source = to_source_frame(interval, spec)
    assert list(source.columns) == ["Hole", "Depth [ft]", "RPM"]
    assert source["Depth [ft]"].iloc[0] == pytest.approx(before * 0.1 / 0.3048)
    back = import_frame(source, spec)["interval"]
    assert back["from_md_m"].to_numpy() == pytest.approx(interval["from_md_m"].to_numpy())
    assert back["to_md_m"].to_numpy() == pytest.approx(interval["to_md_m"].to_numpy())
    assert (back["pass_id"] == 1).all() and (back["config_id"] == "X").all()


def test_offset_and_absolute_source() -> None:
    source = pd.DataFrame(
        {
            "Hole": ["A", "A"],
            "From": [0.0, 0.1],
            "To": [0.1, 0.2],
            "Temp [degC]": [40.0, 50.0],
            "Feed [bar abs]": [101.01325, 201.01325],
            "Air [kPa abs]": [500.0, 600.0],
        }
    )
    spec = ImportMapping.model_validate(
        {
            "fixed": {"config_id": "X"},
            "atmosphere_pa": 101325.0,
            "columns": {
                "hole_id": "Hole",
                "from_md_m": "From",
                "to_md_m": "To",
                "oil_temp_K": {"source": "Temp [degC]", "offset": 273.15},
                "p_feed_A": {"source": "Feed [bar abs]", "scale": 1e5, "pressure": "absolute"},
                "air_p": {"source": "Air [kPa abs]", "scale": 1e3, "pressure": "absolute"},
            },
            "rig_config": {"method": "DTH"},
        }
    )
    back = import_frame(source, spec)["interval"]
    assert back["oil_temp_K"].tolist() == pytest.approx([313.15, 323.15])
    assert back["p_feed_A"].tolist() == pytest.approx([100e5, 200e5])  # stored as gauge
    assert back["air_p"].tolist() == pytest.approx([5e5, 6e5])  # stored as absolute
    assert to_source_frame(back, spec)["Feed [bar abs]"].tolist() == pytest.approx(
        source["Feed [bar abs]"].tolist()
    )


# --------------------------------------------------------- tables of an import


def test_imported_tables_and_quality(interval: pd.DataFrame) -> None:
    source = to_source_frame(interval, mapping())
    source["ROP [m/min]"] = source["ROP [m/min]"].astype(object)
    source.loc[4, "ROP [m/min]"] = "n/a"  # not a number: becomes a blank
    log = import_frame(source, mapping())
    assert set(log) == {"rig_config", "hole", "interval"}
    for name, frame in log.items():
        assert tables.validate(name, frame) == []
    assert np.isnan(log["interval"].loc[4, "rop_m_s"])

    hole = log["hole"]
    assert hole["hole_id"].tolist() == ["H001", "H002", "H003"]
    assert hole["config_id"].tolist() == ["R1", "R1", "R2"]
    assert hole["order"].tolist() == [0, 1, 0]  # order of appearance per configuration
    assert hole["plan_length_m"].isna().all() and hole["t_start_s"].isna().all()
    rig = log["rig_config"].set_index("config_id")
    assert list(rig.index) == ["R1", "R2"]
    assert (rig["method"] == "ROTARY").all() and (rig["log_mode"] == "depth").all()
    assert rig["depth_interval_m"].tolist() == pytest.approx([0.1, 0.1])
    assert rig["calib_wob"].all() and not rig["calib_torque"].any()
    assert not rig["exports_state"].any()
    assert rig["feed_area_A_m2"].isna().all()  # unknown: blank, not zero

    quality = log["interval"]["quality"]
    bit = q.QualityBit
    for flag in (bit.TOOL_UNKNOWN, bit.CALIBRATION_MISSING, bit.POSITION_UNCERTAIN):
        assert ((quality & int(flag)) != 0).all()  # no bit run, no torque calibration, no survey
    assert not (quality & int(bit.NON_DRILLING)).any()
    assert not (quality & int(bit.SATURATED)).any()  # sensor ranges unknown: undecided
    report = check_log(log)
    assert report.ok and report.quality_changed == 0


def test_imported_gap_and_missing_new_length(interval: pd.DataFrame) -> None:
    raw = {**FIELD_MAPPING, "columns": dict(FIELD_MAPPING["columns"])}
    del raw["columns"]["new_length_m"]
    spec = ImportMapping.model_validate(raw)
    source = to_source_frame(interval, spec)
    source.loc[10:13, "RPM"] = np.nan
    log = import_frame(source, spec)
    quality = log["interval"]["quality"]
    assert ((quality & 256) != 0).sum() == 4
    assert log["interval"]["new_length_m"].isna().all()
    assert not (quality & 4).any()  # unknown new length: non-drilling is not decided
    report = check_log(log)
    assert report.ok and report.count("long_gap") == 4


# ------------------------------------------------------------------ bad mappings


@pytest.mark.parametrize(
    "change, message",
    [
        ({"columns": {"hole_id": "Hole"}}, "'config_id' must be given"),
        ({"fixed": {"hole_id": "H1"}}, "are given in both 'fixed' and 'columns'"),
        ({"fixed": {"ucs_MPa": 100}}, "fixed.ucs_MPa: not a column of the interval table"),
        ({"fixed": {"quality": 0}}, "the importer sets the quality columns"),
        (
            {"depth": {"source": "Depth", "interval_m": 0.1}},
            "'depth' and columns ['from_md_m', 'to_md_m'] exclude each other",
        ),
        ({"rig_config": {"method": "AUGER"}}, "rig_config.method must be TH, DTH or ROTARY"),
        ({"rig_config": {"method": "TH", "gain": 2}}, "rig_config.gain: not a settable column"),
        ({"hole": {"hole_id": "H1"}}, "hole.hole_id: not a settable column"),
        ({"unknown": 1}, "Extra inputs are not permitted"),
    ],
)
def test_mapping_errors_name_the_field(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError) as error:
        ImportMapping.model_validate({**FIELD_MAPPING, **change})
    assert message in str(error.value)


def test_mapping_column_errors() -> None:
    columns = dict(FIELD_MAPPING["columns"])
    for change, message in (
        ({"rpm": {"source": "RPM", "pressure": "gauge"}}, "'rpm' is not a pressure channel"),
        ({"rpm": {"source": "RPM", "scale": 0}}, "scale must not be zero"),
        ({"from_md_m": None}, "give 'depth', or both columns.from_md_m and columns.to_md_m"),
    ):
        changed = {k: v for k, v in {**columns, **change}.items() if v is not None}
        with pytest.raises(ValidationError) as error:
            ImportMapping.model_validate({**FIELD_MAPPING, "columns": changed})
        assert message in str(error.value)


def test_missing_source_column_is_named(interval: pd.DataFrame) -> None:
    source = to_source_frame(interval, mapping()).drop(columns="Feed [bar]")
    with pytest.raises(ValueError, match=r"columns.p_feed_A: 'Feed \[bar\]'"):
        import_frame(source, mapping())
    with pytest.raises(ValueError, match="the depth log has no column 'p_damp'"):
        to_source_frame(interval, mapping(columns={**FIELD_MAPPING["columns"], "p_damp": "Damp"}))


# --------------------------------------------------------------- example and CLI


def test_example_mapping_and_log(tmp_path: Path) -> None:
    spec = load_mapping(EXAMPLE_DIR / "mapping.yaml")
    assert spec.read.delimiter == ";" and spec.depth is not None
    paths = import_csv(EXAMPLE_DIR / "vendor_log.csv", spec, tmp_path)
    data, report = check_run(tmp_path)
    assert report.ok and report.findings == ()
    log = data.log["interval"]
    assert len(log) > 100 and log["hole_id"].nunique() == 3
    assert 1.0e6 < log["p_feed_A"].median() < 4.0e7  # Pa, not bar
    assert 0.0 < log["rop_m_s"].median() < 0.1
    assert (log["air_p"].dropna() > units.ATM_PA).all()  # absolute
    assert (log["config_id"] == "RIG-A").all()
    assert (data.log["hole"]["site"] == "example").all()
    manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
    assert manifest["contract_version"] == "1"
    assert manifest["scenario"] == "example_import"
    assert manifest["imported_from"]["file"] == "vendor_log.csv"
    assert manifest["files"]["log/interval.csv"]["rows"] == len(log)
    assert not (tmp_path / "truth").exists()


def test_cli_import_then_check_and_plot(tmp_path: Path) -> None:
    from mwd_sim.io.plots import write_plots

    out = tmp_path / "site"
    args = ["import-csv", str(EXAMPLE_DIR / "vendor_log.csv"), "--out", str(out)]
    result = runner.invoke(app, [*args, "--mapping", str(EXAMPLE_DIR / "mapping.yaml")])
    assert result.exit_code == 0, result.output
    assert "log/interval.csv" in result.output
    checked = runner.invoke(app, ["check", str(out)])
    assert checked.exit_code == 0 and "findings: none" in checked.output
    plots = write_plots(read_run(out), tmp_path / "plots", max_hole_logs=1)
    assert [p.name for p in plots] == ["hole_H001.png"]  # no hole geometry: no plan view
    assert plots[0].stat().st_size > 5000


def test_cli_import_errors(tmp_path: Path) -> None:
    source = str(EXAMPLE_DIR / "vendor_log.csv")
    missing = runner.invoke(
        app, ["import-csv", source, "--mapping", str(tmp_path / "no.yaml"), "--out", str(tmp_path)]
    )
    assert missing.exit_code == 1 and "not found" in missing.output

    raw = yaml.safe_load((EXAMPLE_DIR / "mapping.yaml").read_text(encoding="utf-8"))
    raw["columns"]["p_feed_A"]["pressure"] = "vacuum"
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(raw))
    result = runner.invoke(app, ["import-csv", source, "--mapping", str(bad), "--out", "o"])
    assert result.exit_code == 1
    assert "columns.p_feed_A.pressure" in result.output

    raw["columns"]["p_feed_A"] = "No such column"
    bad.write_text(yaml.safe_dump(raw))
    result = runner.invoke(
        app, ["import-csv", source, "--mapping", str(bad), "--out", str(tmp_path / "o")]
    )
    assert result.exit_code == 1 and "source columns not found" in result.output
    assert not (tmp_path / "o").exists()
