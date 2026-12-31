"""Operating figures and view data (docs/PHASE4.md, work item 3)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from mwd_sim.contract.check import check_run
from mwd_sim.contract.importer import import_csv, load_mapping
from mwd_sim.contract.reader import RunData, read_run
from mwd_sim.contract.writer import write_run
from mwd_sim.io import plots
from mwd_sim.measurement.channels import CHANNELS, field_unit
from mwd_sim.report import kpi, tracks, view

from .conftest import EXAMPLES, example

IMPORT_DIR = Path(__file__).resolve().parents[1] / "examples" / "import"


@pytest.fixture(scope="module")
def run_dirs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """The two time-domain examples as run directories."""
    out = {}
    for name in ("bench_rotary_time", "drift_percussive_time"):
        out[name] = tmp_path_factory.mktemp(name)
        write_run(example(name), out[name], plots=False)
    return out


@pytest.fixture(scope="module")
def bench(run_dirs: dict[str, Path]) -> RunData:
    return read_run(run_dirs["bench_rotary_time"])


@pytest.fixture(scope="module")
def imported(tmp_path_factory: pytest.TempPathFactory) -> RunData:
    out = tmp_path_factory.mktemp("imported")
    import_csv(IMPORT_DIR / "vendor_log.csv", load_mapping(IMPORT_DIR / "mapping.yaml"), out)
    return read_run(out)


def strict_json(data: Any) -> str:
    """JSON text as the API sends it: NaN is an error."""
    return json.dumps(data, allow_nan=False)


# ----------------------------------------------------------------------- figures


@pytest.mark.parametrize("name", EXAMPLES)
def test_figures_match_the_tables(name: str) -> None:
    result = example(name)
    figures = kpi.run_kpis(result.log, result.truth)
    run = figures["run"]
    interval, hole, event = result.log["interval"], result.log["hole"], result.log["event"]
    assert run["holes"] == len(hole)
    assert run["new_length_m"] == pytest.approx(interval["new_length_m"].sum(), rel=1e-5)
    total_h = (hole["t_end_s"] - hole["t_start_s"]).sum() / 3600.0
    assert run["total_time_h"] == pytest.approx(total_h, rel=1e-5)
    assert run["productivity_total_m_per_h"] == pytest.approx(
        interval["new_length_m"].sum() / total_h, rel=1e-5
    )
    counts = event["type"].value_counts()
    for kind in kpi.INTERVENTIONS:
        assert run[f"n_{kind}"] == counts.get(kind, 0)
        assert isinstance(run[f"n_{kind}"], int)
    assert run["bit_changes"] == counts.get("bit_change", 0)
    assert run["n_rod_change"] == counts.get("rod_change", 0)
    work = sum(interval[c].sum() for c in ("work_axial_J", "work_rot_J", "work_impact_J"))
    work += interval["work_lost_J"].sum() if "work_lost_J" in interval else 0.0
    assert run["energy_kwh_per_m"] == pytest.approx(
        work / 3.6e6 / interval["new_length_m"].sum(), rel=1e-5
    )
    span = interval["to_md_m"] - interval["from_md_m"]
    assert run["clean_length_frac"] == pytest.approx(
        span[interval["quality"] == 0].sum() / span.sum(), rel=1e-5
    )
    assert figures["has_truth"] and run["wear_per_m"] is not None

    # Configurations and holes add up to the run.
    assert [c["config_id"] for c in figures["configs"]] == list(
        result.log["rig_config"]["config_id"]
    )
    assert sum(c["new_length_m"] for c in figures["configs"]) == pytest.approx(run["new_length_m"])
    assert sum(c["holes"] for c in figures["configs"]) == len(hole)
    assert [h["hole_id"] for h in figures["holes"]] == list(hole["hole_id"])
    assert sum(h["new_length_m"] for h in figures["holes"]) == pytest.approx(
        run["new_length_m"], rel=1e-4
    )
    assert all(h["bit_changes"] is None for h in figures["holes"])
    percussive = set(result.log["rig_config"]["method"]) != {"ROTARY"}
    assert ("percussive_energy_at_rock_drill" in figures["notes"]) == percussive
    assert {m["key"] for m in figures["metrics"]} == set(run) - {"holes"}
    strict_json(figures)


def test_figures_without_truth_leave_the_wear_blank() -> None:
    result = example("drift_percussive_time")
    figures = kpi.run_kpis(result.log)
    assert not figures["has_truth"]
    assert figures["run"]["wear_per_m"] is None
    assert figures["run"]["new_length_m"] is not None


def test_figures_of_an_imported_log(imported: RunData) -> None:
    assert imported.kind == "imported" and not imported.truth
    figures = kpi.run_kpis(imported.log, imported.truth)
    run = figures["run"]
    interval = imported.log["interval"]
    # The log does not record the new length: the interval lengths stand in, and
    # the result says so.
    assert interval["new_length_m"].isna().all()
    assert figures["notes"] == ["length_from_interval_span"]
    span = (interval["to_md_m"] - interval["from_md_m"]).sum()
    assert run["new_length_m"] == pytest.approx(span)
    assert run["drilling_time_h"] == pytest.approx(
        ((interval["to_md_m"] - interval["from_md_m"]) / interval["rop_m_s"]).sum() / 3600.0,
        rel=1e-5,
    )
    assert run["productivity_drilling_m_per_h"] == pytest.approx(
        run["new_length_m"] / run["drilling_time_h"], rel=1e-5
    )
    # What the tables do not hold stays blank: no times, no work, no events, no bits.
    for key in ("total_time_h", "energy_kwh_per_m", "bit_changes", "n_stop", "wear_per_m"):
        assert run[key] is None, key
    assert len(figures["holes"]) == interval["hole_id"].nunique()
    strict_json(figures)


# ------------------------------------------------------------------------- views


def test_figures_take_blank_integer_cells() -> None:
    """``pass_id`` and ``quality`` are nullable integers. A blank pass is no first pass
    and a blank quality word is no clean interval, with every supported pandas (before
    2.2 both raised)."""
    interval = pd.DataFrame(
        {
            "hole_id": ["H001", "H001", "H001", "H002"],
            "pass_id": pd.array([1, None, 2, 1], dtype="Int64"),
            "from_md_m": [0.0, 1.0, 0.0, 0.0],
            "to_md_m": [1.0, 2.0, 1.0, 1.0],
            "quality": pd.array([0, None, 0, 4], dtype="Int64"),
        }
    )
    assert kpi.logged_length(interval).tolist() == [1.0, 0.0, 0.0, 1.0]
    figures = kpi.figures(interval, None, None, None)
    assert figures["new_length_m"] == pytest.approx(2.0)
    assert figures["clean_length_frac"] == pytest.approx(0.5)


def test_tracks_and_colours_are_defined_once() -> None:
    assert plots.TRACKS is tracks.TRACKS and plots.TIME_TRACKS is tracks.TIME_TRACKS
    assert plots.SERIES is tracks.SERIES and plots.INK is tracks.INK
    table = view.meta()["tracks"]
    assert [t["channel"] for t in table["depth"]] == [t[0] for t in tracks.TRACKS]
    assert [t["channel"] for t in table["time"]] == [t[0] for t in tracks.TIME_TRACKS]
    assert table["colors"]["measured"] == tracks.SERIES
    assert table["colors"]["truth"] == tracks.INK
    feed = next(t for t in table["depth"] if t["channel"] == "p_feed_A")
    assert feed["command"] == "feed_cmd"


def test_meta_gives_the_dictionaries_and_display_units() -> None:
    meta = view.meta()
    channels = {c["name"]: c for c in meta["channels"]}
    assert set(CHANNELS) <= set(channels)
    for name in ("p_feed_A", "rop_m_s", "wob_N", "rpm"):
        unit, factor, offset = field_unit(name)
        assert (channels[name]["display_unit"], channels[name]["factor"]) == (unit, factor)
        assert channels[name]["offset"] == offset
    assert channels["p_feed_A"]["kind"] == "sensor" and channels["wob_N"]["kind"] == "derived"
    assert channels["rpm_cmd"]["kind"] == "command"
    assert channels["rop_true_m_s"]["display_unit"] == "m/min"
    assert {b["bit"]: b["name"] for b in meta["quality_bits"]}[16] == "saturated"
    assert [s["name"] for s in meta["states"]][:3] == ["POSITION", "APPROACH", "COLLAR"]
    assert next(s for s in meta["states"] if s["name"] == "DRILL")["new_depth"]
    assert "flush_only" in meta["event_types"]
    strict_json(meta)


def test_hole_tables_come_column_wise(bench: RunData) -> None:
    interval = bench.log["interval"]
    rows = interval[interval["hole_id"] == "H001"]
    data = view.hole_interval(bench, "H001")
    assert "truth" not in data and "has_truth" not in data
    assert data["rows"] == len(rows)
    assert data["columns"]["rop_m_s"] == rows["rop_m_s"].tolist()
    assert "hole_id" in data["columns"]
    with_truth = view.hole_interval(bench, "H001", truth=True)
    assert with_truth["has_truth"]
    assert len(with_truth["truth"]["rop_true_m_s"]) == len(rows)
    assert "unit_name" in with_truth["truth"] and "hole_id" not in with_truth["truth"]

    sample = view.hole_sample(bench, "H001", columns=["rpm", "state"], truth=True)
    assert list(sample["columns"]) == ["pass_id", "t_s", "seq", "state", "rpm"]
    assert not sample["decimated"] and sample["rows"] == sample["total_rows"] > 10_000
    assert list(sample["truth"]) == []  # none of the picked columns is a truth column
    everything = view.hole_sample(bench, "H001", truth=True)
    assert len(everything["truth"]["x_bit_m"]) == everything["rows"]
    thin = view.hole_sample(bench, "H001", max_rows=1000)
    assert thin["decimated"] and thin["rows"] <= 1000 < thin["total_rows"]
    assert thin["columns"]["t_s"][1] - thin["columns"]["t_s"][0] > 0.15

    events = view.hole_events(bench, "H001", truth=True)
    assert "collar" in events["columns"]["type"] and events["has_truth"]
    assert set(events["truth"]) >= {"md_start_m", "type", "cause"}
    strict_json([data, with_truth, everything, events])
    with pytest.raises(view.NotFound, match="hole 'H999'"):
        view.hole_interval(bench, "H999")


def test_blanks_are_null_and_never_nan(bench: RunData) -> None:
    # Rotary: no percussion channel; the first rows have no rate before contact.
    data = view.hole_interval(bench, "H001", truth=True)
    text = strict_json(data)
    assert "NaN" not in text
    frame = pd.DataFrame({"a": [1.0, np.nan], "b": pd.array([1, None], dtype="Int64")})
    frame["c"] = ["x", None]
    frame["d"] = [True, False]
    assert view.columns_json(frame) == {
        "a": [1.0, None],
        "b": [1, None],
        "c": ["x", None],
        "d": [True, False],
    }
    assert view.json_list(np.array([1.23456789, np.nan, 1e-9]), rounded=True) == [
        1.23457,
        None,
        1e-9,
    ]


def test_views_without_truth_say_so(imported: RunData) -> None:
    hole_id = imported.log["hole"]["hole_id"].iloc[0]
    data = view.hole_interval(imported, hole_id, truth=True)
    assert data["has_truth"] is False and "truth" not in data
    events = view.hole_events(imported, hole_id, truth=True)
    assert events == {"hole_id": hole_id, "columns": {}, "has_truth": False}
    with pytest.raises(view.NotFound, match="no time log"):
        view.hole_sample(imported, hole_id)
    summary = view.run_summary(imported)
    assert summary["kind"] == "imported"
    assert not (summary["has_truth"] or summary["has_geology"] or summary["has_time_log"])
    strict_json(summary)


def test_interval_detail_names_what_each_value_is(bench: RunData) -> None:
    detail = view.interval_detail(bench, "H001", 60, truth=True)
    values = {v["name"]: v for v in detail["values"]}
    assert values["p_feed_A"]["kind"] == "sensor" and values["p_feed_A"]["unit"] == "Pa_g"
    assert values["wob_N"]["kind"] == "derived" and values["wob_N"]["value"] is not None
    assert values["work_rot_J"]["value"] > 0
    assert detail["config_id"] == "R1-A" and detail["config"]["method"] == "ROTARY"
    assert detail["calibration"] == {"wob": True, "torque": True}
    assert detail["run_id"] == "R1-A-B01"
    assert detail["tool_run"]["bit_type"] == "X30/S30" and detail["tool_run"]["drilled_m"] > 0
    assert detail["truth"]["unit_name"] and detail["truth"]["rop_true_m_s"] > 0
    assert (detail["from_md_m"], detail["to_md_m"]) == (3.0, 3.05)
    # Channels that the configuration knows but does not record: listed with the reason.
    not_installed = [v["name"] for v in detail["values"] if v.get("blank_reason")]
    assert not_installed and all(
        values[name]["blank_reason"] == "not_installed" for name in not_installed
    )
    assert {"p_perc", "work_impact_J"} <= set(not_installed) and "md_m" not in values
    strict_json(detail)

    # An interval with quality bits: their names and fractions.
    interval = bench.log["interval"]
    rows = interval[interval["hole_id"] == "H001"].reset_index(drop=True)
    flagged = int(rows.index[rows["quality"] != 0][0])
    bits = view.interval_detail(bench, "H001", flagged)["quality"]
    assert bits["value"] == rows["quality"][flagged]
    assert sum(b["bit"] for b in bits["bits"]) == bits["value"]
    names = {b["name"] for b in bits["bits"]}
    assert names <= {"non_drilling", "control_intervention", "saturated", "reentry"}
    assert all(0.0 < b["fraction"] <= 1.0 for b in bits["bits"])
    with pytest.raises(view.NotFound, match="no interval 300"):
        view.interval_detail(bench, "H001", 300)


def test_interval_detail_gives_the_reason_of_a_blank(imported: RunData, bench: RunData) -> None:
    hole_id = imported.log["hole"]["hole_id"].iloc[0]
    detail = view.interval_detail(imported, hole_id, 5)
    values = {v["name"]: v for v in detail["values"]}
    # The imported configuration has no calibration: the derived channels are blank.
    assert detail["calibration"] == {"wob": False, "torque": False}
    for name in ("wob_N", "torque_bit_Nm", "se_MPa"):
        assert values[name]["value"] is None
        assert values[name]["blank_reason"] == "no_calibration"
    assert values["rop_m_s"]["value"] is not None
    assert detail["tool_run"] is None and detail["run_id"] is None
    assert {b["name"] for b in detail["quality"]["bits"]} >= {"tool_unknown", "calibration_missing"}

    # A sensor that the configuration lists but did not install has no column.
    document = dict(bench.rig_documents["R1-A"])
    channels = dict(document["channels"])
    channels["p_damp"] = {"installed": False, "range": [0.0, 1.0], "resolution": 1.0}
    patched = RunData(
        root=bench.root,
        name=bench.name,
        log=bench.log,
        truth=bench.truth,
        manifest=bench.manifest,
        rig_documents={"R1-A": document | {"channels": channels}},
    )
    values = {v["name"]: v for v in view.interval_detail(patched, "H001", 60)["values"]}
    assert values["p_damp"] == {
        "name": "p_damp",
        "kind": "sensor",
        "unit": "Pa_g",
        "value": None,
        "blank_reason": "not_installed",
    }

    # No new depth in the interval: no rate and no specific energy.
    interval = bench.log["interval"].copy()
    row = interval.index[interval["hole_id"] == "H001"][60]
    interval.loc[row, ["new_length_m", "rop_m_s", "se_MPa"]] = [0.0, np.nan, np.nan]
    stopped = RunData(
        root=bench.root,
        name=bench.name,
        log=bench.log | {"interval": interval},
        rig_documents=bench.rig_documents,
    )
    values = {v["name"]: v for v in view.interval_detail(stopped, "H001", 60)["values"]}
    assert values["rop_m_s"]["blank_reason"] == "no_new_depth"
    assert values["se_MPa"]["blank_reason"] == "no_new_depth"


def test_paths_place_the_intervals(bench: RunData, imported: RunData) -> None:
    data = view.paths(bench, "rop_m_s")
    assert [h["hole_id"] for h in data["holes"]] == ["H001", "H002"]
    first = data["holes"][0]
    assert first["collar_m"] == [7.0, 6.0, 16.0]
    east, north, up = first["points_m"]
    # A vertical hole: the centres go down from the collar.
    assert set(east) == {7.0} and set(north) == {6.0}
    assert up[0] == pytest.approx(16.0 - first["md_m"][0])
    assert len(first["values"]) == len(first["md_m"]) == len(up)
    low, high = data["range"]
    assert low <= min(v for v in first["values"] if v is not None) <= high
    assert data["unit"]["unit"] == "m/min"
    assert "values" not in view.paths(bench)["holes"][0]
    with pytest.raises(view.NotFound, match="no column 'p_perc'"):
        view.paths(bench, "p_perc")
    # A log without positions: the holes are listed without points.
    assert view.paths(imported, "rop_m_s")["holes"][0]["points_m"] is None
    strict_json(data)


def test_run_summary(bench: RunData) -> None:
    summary = view.run_summary(bench)
    assert summary["name"] == "bench_rotary_time" and summary["kind"] == "simulated"
    assert summary["engine"] == "time_domain"
    assert summary["has_truth"] and summary["has_geology"] and summary["has_time_log"]
    assert not summary["has_prediction"]
    assert summary["holes"]["hole_id"] == ["H001", "H002"]
    assert summary["configs"]["config_id"] == ["R1-A"]
    assert "rop_m_s" in summary["channels"] and "hole_id" not in summary["channels"]
    assert "feed_cmd" in summary["sample_channels"]
    assert "sample" in summary["tables"]["log"] and "sample_truth" in summary["tables"]["truth"]
    strict_json(summary)


# -------------------------------------------------------------------- prediction


def prediction_rows() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "model_id": "m1",
            "hole_id": "H001",
            "pass_id": 1,
            "from_md_m": [0.0, 0.05, 0.1],
            "to_md_m": [0.05, 0.1, 0.15],
            "target": "ucs_MPa",
            "value": [80.0, 82.5, None],
            "lower": [70.0, 71.0, None],
            "upper": [95.0, 96.0, None],
            "out_of_range": [False, True, None],
            "withheld_reason": [None, None, "low_confidence"],
            "input_version": "v1",
        }
    )


def test_a_prediction_table_written_by_hand_is_read(
    run_dirs: dict[str, Path], tmp_path: Path
) -> None:
    import shutil

    root = tmp_path / "run"
    shutil.copytree(run_dirs["bench_rotary_time"], root)
    (root / "prediction").mkdir()
    prediction_rows().to_csv(root / "prediction" / "m1.csv", index=False)
    other = prediction_rows().assign(model_id="m2", hole_id="H002")
    other.to_csv(root / "prediction" / "m2.csv", index=False)
    data, report = check_run(root)
    assert report.ok, [f.message for f in report.findings]
    assert data.prediction is not None and len(data.prediction) == 6
    assert report.rows["prediction"] == 6
    assert "prediction" not in data.log and "prediction" not in data.truth

    shown = view.hole_prediction(data, "H001")
    assert shown["rows"] == 3
    assert shown["columns"]["value"] == [80.0, 82.5, None]
    assert shown["columns"]["out_of_range"] == [False, True, None]
    assert shown["columns"]["withheld_reason"] == [None, None, "low_confidence"]
    assert shown["columns"]["pass_id"] == [1, 1, 1]
    strict_json(shown)
    summary = view.run_summary(data)
    assert summary["has_prediction"] and summary["prediction_targets"] == ["ucs_MPa"]
    assert view.hole_prediction(read_run(run_dirs["bench_rotary_time"]), "H001")["rows"] == 0


def test_the_checker_reports_what_a_prediction_table_gets_wrong(
    run_dirs: dict[str, Path], tmp_path: Path
) -> None:
    import shutil

    root = tmp_path / "run"
    shutil.copytree(run_dirs["bench_rotary_time"], root)
    (root / "prediction").mkdir()
    rows = prediction_rows().assign(confidence=0.9).drop(columns="value")
    rows.loc[2, "hole_id"] = "H777"
    rows.to_csv(root / "prediction" / "bad.csv", index=False)
    _, report = check_run(root)
    messages = [f.message for f in report.findings if f.table == "prediction"]
    assert not report.ok
    assert "prediction: unknown column 'confidence'" in messages
    assert "prediction: required column 'value' is missing" in messages
    assert any("hole_id not in the hole table: H777" in m for m in messages)
