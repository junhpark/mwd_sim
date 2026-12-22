// Strategy comparison (docs/PHASE4.md, design 6): a scenario and a few variants of
// it are run in the same rock; their figures stand in a table and as bars, and the
// log of the same hole is drawn for all of them. The figures come from the server.

import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { api, type Schemas } from "../api/client";
import { fetchCached, useResource } from "../api/resource";
import {
  barShares,
  changeText,
  draftsOf,
  freshName,
  MAX_VARIANTS,
  problemsOf,
  type VariantDraft,
  variantsOf,
} from "../compare/model";
import { formatNumber, formatTime } from "../format";
import { reportError } from "../state/errors";
import { useMeta } from "../state/meta";
import { S } from "../strings";
import type { Columns } from "../tracks/data";
import { type DrawText, seriesColor } from "../tracks/draw";
import { overlayTracks } from "../tracks/model";
import { TrackView } from "../tracks/TrackView";

type Comparison = Schemas["Comparison"];
type CompareList = Schemas["CompareList"];
type Job = Schemas["Job"];

const C = S.compare;
const POLL_MS = 400;
const DEFAULT_METRIC = "productivity_total_m_per_h";

const TEXT: DrawText = {
  eventLabel: (type) => S.events[type] ?? type,
  axisTitle: S.viewer.depthAxis,
  roleLabel: S.viewer.legend,
  blank: S.viewer.blank,
  withheld: S.viewer.withheld,
};

const rowName = (name: string) => (name === "base" ? C.base : name);

// -------------------------------------------------------------------- builder

function Builder({ lists, onStarted }: { lists: CompareList; onStarted: (job: Job) => void }) {
  const [presets, setPresets] = useState<Schemas["PresetInfo"][]>([]);
  const [example, setExample] = useState("");
  const [base, setBase] = useState("");
  const [name, setName] = useState("");
  const [drafts, setDrafts] = useState<VariantDraft[]>([]);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    (exampleName: string) => {
      const found = lists.examples.find((item) => item.name === exampleName);
      if (!found) return;
      setExample(found.name);
      setBase(found.base);
      setName(found.name);
      setDrafts(draftsOf(found.variants));
    },
    [lists.examples],
  );

  useEffect(() => {
    let live = true;
    api
      .presets()
      .then((list) => {
        if (live) setPresets(list.presets);
      })
      .catch(reportError);
    return () => {
      live = false;
    };
  }, []);
  // Start from the first example.
  useEffect(() => {
    if (drafts.length === 0 && base === "" && lists.examples[0]) load(lists.examples[0].name);
  }, [lists.examples, drafts.length, base, load]);

  const problems = problemsOf(drafts);
  const ready = base !== "" && drafts.length > 0 && problems.every((problem) => problem === null) && !busy;
  const edit = (index: number, change: (draft: VariantDraft) => VariantDraft) =>
    setDrafts((list) => list.map((draft, i) => (i === index ? change(draft) : draft)));

  const start = async () => {
    setBusy(true);
    try {
      const { yaml } = await api.preset(base);
      onStarted(await api.startComparison(yaml, variantsOf(drafts), name.trim() || undefined));
    } catch (error) {
      reportError(error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="panel compare-builder" data-testid="compare-builder">
      <h2>{C.newTitle}</h2>
      <p className="muted small">{C.intro}</p>
      <div className="fields">
        <label className="field">
          <span>{C.example}</span>
          <select data-testid="compare-example" value={example} onChange={(e) => load(e.target.value)}>
            {example === "" && <option value="">{C.noExample}</option>}
            {lists.examples.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name}
                {item.note ? ` · ${item.note}` : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{C.baseScenario}</span>
          <select data-testid="compare-base" value={base} onChange={(e) => setBase(e.target.value)}>
            {base === "" && <option value="" />}
            {presets.map((item) => (
              <option key={item.name} value={item.name}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>{C.name}</span>
          <input data-testid="compare-name" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
      </div>

      <div className="variant-list">
        {drafts.map((draft, index) => (
          <div className="card variant" key={index} data-testid="variant" data-problem={problems[index] ?? ""}>
            <div className="row">
              <label className="field">
                <span>{C.variantName}</span>
                <input
                  data-testid="variant-name"
                  value={draft.name}
                  aria-invalid={["name", "base", "repeated"].includes(problems[index] ?? "")}
                  onChange={(e) => edit(index, (d) => ({ ...d, name: e.target.value }))}
                />
              </label>
              <span className="row-actions">
                <button
                  className="btn btn-icon"
                  title={C.removeVariant}
                  aria-label={C.removeVariant}
                  data-testid="remove-variant"
                  onClick={() => setDrafts((list) => list.filter((_, i) => i !== index))}
                >
                  ×
                </button>
              </span>
            </div>
            {draft.changes.map((change, k) => (
              <div className="row change" key={k}>
                <input
                  className="text-input change-path mono"
                  data-testid="change-path"
                  placeholder="equipment.0.control.rpm"
                  value={change.path}
                  onChange={(e) =>
                    edit(index, (d) => ({
                      ...d,
                      changes: d.changes.map((c, j) => (j === k ? { ...c, path: e.target.value } : c)),
                    }))
                  }
                />
                <span className="muted">=</span>
                <input
                  className="text-input change-value"
                  data-testid="change-value"
                  value={change.value}
                  onChange={(e) =>
                    edit(index, (d) => ({
                      ...d,
                      changes: d.changes.map((c, j) => (j === k ? { ...c, value: e.target.value } : c)),
                    }))
                  }
                />
                <button
                  className="btn btn-icon"
                  title={C.removeChange}
                  aria-label={C.removeChange}
                  onClick={() => edit(index, (d) => ({ ...d, changes: d.changes.filter((_, j) => j !== k) }))}
                >
                  ×
                </button>
              </div>
            ))}
            <div className="row">
              <button
                className="btn btn-quiet"
                data-testid="add-change"
                onClick={() => edit(index, (d) => ({ ...d, changes: [...d.changes, { path: "", value: "" }] }))}
              >
                + {C.addChange}
              </button>
              {problems[index] && <span className="field-error">{C.problems[problems[index]]}</span>}
            </div>
          </div>
        ))}
      </div>
      <div className="row">
        <button
          className="btn"
          data-testid="add-variant"
          disabled={drafts.length >= MAX_VARIANTS}
          onClick={() =>
            setDrafts((list) => [
              ...list,
              { name: freshName(list.map((d) => d.name)), changes: [{ path: "equipment.0.control.rpm", value: "" }] },
            ])
          }
        >
          + {C.addVariant}
        </button>
        <span className="muted small">{C.variantLimit(MAX_VARIANTS)}</span>
        <button className="btn btn-primary toolbar-end" data-testid="compare-run" disabled={!ready} onClick={start}>
          ▶ {C.run}
        </button>
      </div>
    </div>
  );
}

// --------------------------------------------------------------------- result

function MetricTable({ data, colors }: { data: Comparison; colors: string[] }) {
  const metrics = data.metrics.filter((metric) => data.has_truth || !metric.needs_truth);
  return (
    <div className="table-scroll">
      <table className="table compare-table" data-testid="compare-table">
        <thead>
          <tr>
            <th>{C.variant}</th>
            {metrics.map((metric) => (
              <th key={metric.key} className="num" title={metric.key}>
                {C.metrics[metric.key] ?? metric.key}
                <div className="muted small">{metric.unit === "count" || metric.unit === "1" ? "" : metric.unit}</div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rows.map((row, i) => (
            <tr key={row.name} data-testid="compare-row" data-name={row.name} data-missing={row.missing ? 1 : 0}>
              <td>
                <div className="variant-cell">
                  <i className="swatch" style={{ background: colors[i] }} />
                  <strong>{rowName(row.name)}</strong>
                  {!row.missing && (
                    <Link to={`/runs/${encodeURIComponent(row.run_id)}`} className="small">
                      {C.openRun}
                    </Link>
                  )}
                </div>
                <div className="muted small">
                  {row.missing
                    ? C.missing
                    : Object.entries(row.changes)
                        .map(([path, value]) => changeText(path, value))
                        .join(", ") || C.asWritten}
                </div>
              </td>
              {metrics.map((metric) => (
                <td key={metric.key} className="num" data-metric={metric.key}>
                  {formatNumber(row.kpi?.[metric.key] as number | null | undefined, 4)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Bars({
  data,
  colors,
  metric,
  onMetric,
}: {
  data: Comparison;
  colors: string[];
  metric: string;
  onMetric: (key: string) => void;
}) {
  const metrics = data.metrics.filter((item) => data.has_truth || !item.needs_truth);
  const chosen = metrics.find((item) => item.key === metric) ?? metrics[0]!;
  const values = data.rows.map((row) => (row.kpi?.[chosen.key] as number | null | undefined) ?? null);
  const shares = barShares(values);
  const unit = chosen.unit === "count" || chosen.unit === "1" ? "" : ` ${chosen.unit}`;
  return (
    <div className="compare-bars" data-testid="compare-bars" data-metric={chosen.key}>
      <label className="field-inline">
        <span>{C.metric}</span>
        <select data-testid="bar-metric" value={chosen.key} onChange={(e) => onMetric(e.target.value)}>
          {metrics.map((item) => (
            <option key={item.key} value={item.key}>
              {C.metrics[item.key] ?? item.key}
            </option>
          ))}
        </select>
      </label>
      <div className="bars">
        {data.rows.map((row, i) => (
          <div className="bar-row" key={row.name} title={`${rowName(row.name)}: ${formatNumber(values[i], 5)}${unit}`}>
            <span className="bar-name">{rowName(row.name)}</span>
            <span className="bar-track">
              <span
                className="bar"
                data-testid="bar"
                data-share={shares[i]!.toFixed(4)}
                style={{ width: `${shares[i]! * 100}%`, background: colors[i] }}
              />
            </span>
            <span className="bar-value">
              {formatNumber(values[i], 4)}
              {values[i] == null ? "" : unit}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** The depth log of one hole in every run of the comparison. */
function useHoleTables(data: Comparison, hole: string): { name: string; columns: Columns }[] | null {
  const [found, setFound] = useState<{ key: string; tables: { name: string; columns: Columns }[] } | null>(null);
  const rows = useMemo(() => data.rows.filter((row) => !row.missing), [data.rows]);
  const key = `${data.compare_id}/${hole}/${rows.map((row) => row.run_id).join(",")}`;
  useEffect(() => {
    if (!hole) return;
    let live = true;
    Promise.all(
      rows.map((row) =>
        fetchCached<Schemas["HoleTable"]>(
          `/runs/${encodeURIComponent(row.run_id)}/holes/${encodeURIComponent(hole)}/interval`,
        ),
      ),
    )
      .then((tables) => {
        if (!live) return;
        setFound({ key, tables: tables.map((table, i) => ({ name: rows[i]!.name, columns: table.columns as Columns })) });
      })
      .catch(reportError);
    return () => {
      live = false;
    };
  }, [key, hole, rows]);
  return found?.key === key ? found.tables : null;
}

function Overlay({ data, colors }: { data: Comparison; colors: string[] }) {
  const meta = useMeta((state) => state.meta);
  const [hole, setHole] = useState(data.holes[0] ?? "");
  const [cursor, setCursor] = useState<number | null>(null);
  const tables = useHoleTables(data, hole);
  const set = useMemo(() => {
    if (!meta || !tables) return null;
    // A table keeps the colour slot of its row, also when a run before it is gone.
    const slots = new Map(data.rows.map((row, i) => [row.name, i]));
    const tracks = overlayTracks(tables, meta);
    for (const track of tracks.tracks) {
      if (track.type !== "curve") continue;
      for (const series of track.series) series.slot = slots.get(series.name) ?? 0;
    }
    return tracks;
  }, [meta, tables, data.rows]);

  if (data.holes.length === 0) return <p className="muted">{C.noSharedHole}</p>;
  return (
    <div className="compare-overlay" data-testid="compare-overlay" data-hole={hole}>
      <div className="toolbar-group">
        <label className="field-inline">
          <span>{S.viewer.hole}</span>
          <select data-testid="overlay-hole" value={hole} onChange={(e) => setHole(e.target.value)}>
            {data.holes.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
        <span className="legend" data-testid="overlay-legend">
          {data.rows.map((row, i) =>
            row.missing ? null : (
              <span className="legend-item" key={row.name}>
                <i className="swatch" style={{ background: colors[i] }} />
                {rowName(row.name)}
              </span>
            ),
          )}
        </span>
      </div>
      <div className="compare-tracks">
        {meta && set && set.tracks.length > 0 ? (
          <TrackView
            set={set}
            meta={meta}
            text={TEXT}
            cursor={cursor}
            selection={null}
            onCursor={setCursor}
            onPick={() => undefined}
            resetLabel={S.viewer.resetZoom}
          />
        ) : (
          <div className="tracks-empty muted">{S.common.loading}</div>
        )}
      </div>
    </div>
  );
}

function Result({ data }: { data: Comparison }) {
  const meta = useMeta((state) => state.meta);
  const [metric, setMetric] = useState(DEFAULT_METRIC);
  if (!meta) return null;
  const colors = data.rows.map((_, slot) => seriesColor({ role: "variant", slot }, meta.tracks.colors));
  return (
    <div className="compare-result" data-testid="compare-result" data-id={data.compare_id}>
      {data.notes.length > 0 && (
        <div className="notice" data-testid="compare-notes">
          {data.notes.map((note) => (
            <div key={note}>{C.notes[note] ?? note}</div>
          ))}
        </div>
      )}
      <div className="panel compare-panel">
        <h3>{C.table}</h3>
        <MetricTable data={data} colors={colors} />
      </div>
      <div className="compare-lower">
        <div className="panel compare-panel">
          <h3>{C.bars}</h3>
          <Bars data={data} colors={colors} metric={metric} onMetric={setMetric} />
        </div>
        <div className="panel compare-panel compare-overlay-panel">
          <h3>{C.overlay}</h3>
          <Overlay key={data.compare_id} data={data} colors={colors} />
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------- page

export function Compare() {
  const { compareId } = useParams();
  const navigate = useNavigate();
  const [lists, setLists] = useState<CompareList | null>(null);
  const [truth, setTruth] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const result = useResource<Comparison>(compareId ? `/compare/${encodeURIComponent(compareId)}` : null, { truth });

  const reload = useCallback(() => {
    api.comparisons().then(setLists).catch(reportError);
  }, []);
  useEffect(reload, [reload]);

  // Follow the job until the runs are done, then open the comparison.
  const running = job !== null && (job.state === "queued" || job.state === "running");
  useEffect(() => {
    if (!job || !running) return;
    const timer = setTimeout(async () => {
      try {
        setJob(await api.job(job.job_id));
      } catch (error) {
        reportError(error);
        setJob(null);
      }
    }, POLL_MS);
    return () => clearTimeout(timer);
  }, [job, running]);
  useEffect(() => {
    if (job?.state !== "done" || !job.result_id) return;
    reload();
    setJob(null);
    navigate(`/compare/${encodeURIComponent(job.result_id)}`);
  }, [job, navigate, reload]);

  if (!lists) return <div className="page muted">{S.common.loading}</div>;
  const data = compareId && result.data?.compare_id === compareId ? result.data : null;
  return (
    <div className="compare" data-testid="compare">
      <div className="toolbar">
        <div className="toolbar-group">
          <label className="field-inline">
            <span>{C.title}</span>
            <select
              data-testid="compare-select"
              value={compareId ?? ""}
              onChange={(e) => navigate(e.target.value ? `/compare/${encodeURIComponent(e.target.value)}` : "/compare")}
            >
              <option value="">{C.newOne}</option>
              {lists.comparisons.map((item) => (
                <option key={item.compare_id} value={item.compare_id}>
                  {item.name} · {formatTime(item.created_utc)} · {C.rowCount(item.variants.length)}
                </option>
              ))}
            </select>
          </label>
        </div>
        {data && (
          <div className="toolbar-group">
            <label className="check" title={C.truthTitle}>
              <input
                type="checkbox"
                data-testid="compare-truth"
                checked={truth}
                onChange={(e) => setTruth(e.target.checked)}
              />
              {C.truth}
            </label>
          </div>
        )}
      </div>

      {job && (
        <div className={`notice ${job.state === "failed" ? "notice-error" : "notice-ok"}`} data-testid="compare-job">
          {job.state === "failed" ? (
            <span>{C.failed(job.error ?? "")}</span>
          ) : (
            <>
              <span>{job.state === "queued" ? S.scenario.queued : C.running(job.done, job.total)}</span>
              <progress value={job.done} max={Math.max(1, job.total)} />
            </>
          )}
        </div>
      )}

      {compareId ? (
        data ? (
          <Result data={data} />
        ) : (
          <div className="page muted">{result.failed ? C.notFound : S.common.loading}</div>
        )
      ) : (
        <Builder lists={lists} onStarted={setJob} />
      )}
    </div>
  );
}
