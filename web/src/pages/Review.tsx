// The result screen (docs/PHASE5.md, design 9): the operating figures of a record in
// large numbers and the penetration rate of every hole as a small plot. The figures
// are those of GET /api/runs/<run_id>/kpi; this screen only changes display units.

import { scaleLinear } from "d3-scale";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { api, type RunSummary, type Schemas } from "../api/client";
import { useResource } from "../api/resource";
import { formatDuration } from "../format";
import { useMeta } from "../state/meta";
import { useSession } from "../state/session";
import { S } from "../strings";

type Cell = number | string | null;
type Kpi = Schemas["Kpi"];

const T = S.review;
export const MOST_PLOTS = 12; // holes with a small plot; the rest are in the analysis screens
const S_PER_H = 3600;

const finite = (cell: Cell | boolean | undefined): number | null => (typeof cell === "number" && Number.isFinite(cell) ? cell : null);

interface Figure {
  key: string;
  unit: string;
  text: (value: number) => string;
}

// The figures of the top row, by their keys in the KPI response.
const FIGURES: Figure[] = [
  { key: "new_length_m", unit: "m", text: (value) => value.toFixed(2) },
  { key: "total_time_h", unit: "", text: (value) => formatDuration(value * S_PER_H) },
  { key: "productivity_drilling_m_per_h", unit: "m/h", text: (value) => value.toFixed(1) },
  { key: "n_rod_change", unit: T.times, text: (value) => String(value) },
  { key: "n_limit", unit: T.times, text: (value) => String(value) },
  { key: "n_anti_jam", unit: T.times, text: (value) => String(value) },
];

const W = 260;
const H = 120;
const PAD = { left: 34, right: 8, top: 8, bottom: 20 };

/** The penetration rate of one hole against depth. */
function RatePlot({
  runId,
  holeId,
  figures,
  depth_m,
  top,
  onPeak,
}: {
  runId: string;
  holeId: string;
  figures: Kpi["holes"][number] | undefined;
  depth_m: number; // the deepest hole of the record: one depth axis for all
  top: number; // the largest rate of the plots, in the display unit: one rate axis for all
  onPeak: (holeId: string, peak: number) => void;
}) {
  const meta = useMeta((state) => state.meta);
  const table = useResource<Schemas["HoleTable"]>(`/runs/${encodeURIComponent(runId)}/holes/${encodeURIComponent(holeId)}/interval`);
  const channel = meta?.channels.find((item) => item.name === "rop_m_s");
  const [hover, setHover] = useState<number | null>(null);
  const points = useMemo(() => {
    const columns = table.data?.columns as Record<string, Cell[] | undefined> | undefined;
    if (!columns || !channel) return null;
    const from = columns.from_md_m ?? [];
    const to = columns.to_md_m ?? [];
    return (columns.rop_m_s ?? []).map((cell, i) => {
      const [a, b, rate] = [finite(from[i]), finite(to[i]), finite(cell)];
      // A missing value stays missing: the line breaks there.
      return { md: a != null && b != null ? (a + b) / 2 : null, rate: rate == null ? null : rate * channel.factor + channel.offset };
    });
  }, [table.data, channel]);
  const peak = useMemo(() => (points ? Math.max(0, ...points.map((point) => point.rate ?? 0)) : null), [points]);
  useEffect(() => {
    if (peak !== null) onPeak(holeId, peak);
  }, [peak, holeId, onPeak]);

  const x = scaleLinear([0, Math.max(depth_m, 1e-6)], [PAD.left, W - PAD.right]);
  const y = scaleLinear([0, Math.max(top, 1e-6)], [H - PAD.bottom, PAD.top]);
  let path = "";
  let pen = false;
  for (const point of points ?? []) {
    if (point.md == null || point.rate == null) {
      pen = false;
      continue;
    }
    path += `${pen ? "L" : "M"}${x(point.md).toFixed(1)} ${y(point.rate).toFixed(1)}`;
    pen = true;
  }
  const near = hover == null || !points ? null : points.reduce<(typeof points)[number] | null>((best, point) => {
    if (point.md == null || point.rate == null) return best;
    return best == null || Math.abs(point.md - hover) < Math.abs(best.md! - hover) ? point : best;
  }, null);
  const length = finite(figures?.new_length_m);
  const time = finite(figures?.total_time_h);
  return (
    <figure className="rate-plot" data-testid={`rate-${holeId}`} data-rows={points?.length ?? 0} data-drawn={path ? 1 : 0}>
      <figcaption>
        <strong>{holeId}</strong>
        <span>
          {length != null ? `${length.toFixed(2)} m` : ""}
          {time != null ? ` · ${formatDuration(time * S_PER_H)}` : ""}
        </span>
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={T.rateOf(holeId)}
        onPointerMove={(event) => {
          const box = event.currentTarget.getBoundingClientRect();
          setHover(x.invert(((event.clientX - box.left) / box.width) * W));
        }}
        onPointerLeave={() => setHover(null)}
      >
        <line x1={PAD.left} y1={y(0)} x2={W - PAD.right} y2={y(0)} className="rate-axis" />
        <line x1={PAD.left} y1={y(top)} x2={W - PAD.right} y2={y(top)} className="rate-grid" />
        <text x={PAD.left - 4} y={y(top) + 4} textAnchor="end" className="rate-tick">
          {top.toFixed(top < 10 ? 1 : 0)}
        </text>
        <text x={PAD.left - 4} y={y(0)} textAnchor="end" className="rate-tick">
          0
        </text>
        <text x={PAD.left} y={H - 5} className="rate-tick">
          0
        </text>
        <text x={W - PAD.right} y={H - 5} textAnchor="end" className="rate-tick">
          {depth_m.toFixed(1)} m
        </text>
        {path && <path d={path} className="rate-line" stroke={meta?.tracks.colors.measured} />}
        {near && (
          <g>
            <line x1={x(near.md!)} y1={PAD.top} x2={x(near.md!)} y2={y(0)} className="rate-cursor" />
            <circle cx={x(near.md!)} cy={y(near.rate!)} r="3.5" className="rate-dot" fill={meta?.tracks.colors.measured} />
          </g>
        )}
      </svg>
      <p className="rate-read" aria-live="off">
        {near ? `${near.md!.toFixed(2)} m · ${near.rate!.toFixed(2)} ${channel?.display_unit ?? ""}` : table.failed ? T.noLog : "\u00a0"}
      </p>
    </figure>
  );
}

export function Review() {
  const { runId = "" } = useParams();
  const setReview = useSession((state) => state.setReview);
  const meta = useMeta((state) => state.meta);
  const base = `/runs/${encodeURIComponent(runId)}`;
  const run = useResource<RunSummary>(base);
  const kpi = useResource<Kpi>(`${base}/kpi`);
  useEffect(() => {
    if (run.data) setReview(runId);
    else if (run.failed) setReview(null);
  }, [run.data, run.failed, runId, setReview]);

  const [peaks, setPeaks] = useState<Record<string, number>>({});
  useEffect(() => setPeaks({}), [runId]);
  const onPeak = useCallback(
    (holeId: string, peak: number) => setPeaks((last) => (last[holeId] === peak ? last : { ...last, [holeId]: peak })),
    [],
  );

  if (run.failed) {
    return (
      <div className="page review">
        <div className="notice" role="alert" data-testid="review-missing">
          {T.missing} <Link to="/">{T.newSite}</Link>
        </div>
      </div>
    );
  }
  if (!run.data || !kpi.data || !meta) return <div className="page review muted">{S.common.loading}</div>;

  const holeIds = ((run.data.holes.hole_id ?? []) as Cell[]).map(String);
  const shown = holeIds.slice(0, MOST_PLOTS);
  const byHole = new Map(kpi.data.holes.map((row) => [String(row.hole_id), row]));
  const depth_m = Math.max(0, ...shown.map((id) => finite(byHole.get(id)?.new_length_m) ?? 0));
  // One rate axis for all holes, ending on a round number above the largest value.
  const top = scaleLinear([0, Math.max(1e-6, ...Object.values(peaks))], [0, 1]).nice(4).domain()[1]!;
  const rate = meta.channels.find((item) => item.name === "rop_m_s");
  return (
    <div className="page review" data-testid="review" data-run={runId} data-kind={run.data.kind}>
      <div className="page-head">
        <div>
          <h1>{T.title}</h1>
          <p className="muted" data-testid="review-name">
            {run.data.name} · <span className={`badge badge-${run.data.kind}`}>{S.runs.kind[run.data.kind] ?? run.data.kind}</span> ·{" "}
            {T.holes(holeIds.length)}
          </p>
        </div>
        <div className="review-actions">
          {run.data.has_time_log ? (
            <Link className="btn btn-primary" data-testid="review-replay" to={`/replay/${encodeURIComponent(runId)}`}>
              {T.replay}
            </Link>
          ) : (
            <span className="btn disabled" aria-disabled="true" title={T.noReplay} data-testid="review-replay">
              {T.replay}
            </span>
          )}
          <Link className="btn" data-testid="review-analyse" to={`/runs/${encodeURIComponent(runId)}`}>
            {T.analyse}
          </Link>
          <a className="btn" data-testid="review-download" href={api.downloadUrl(runId)} download>
            {T.download}
          </a>
          <Link className="btn" data-testid="review-new" to="/">
            {T.newSite}
          </Link>
        </div>
      </div>

      <section className="review-figures" aria-label={T.figures}>
        {FIGURES.map((figure) => {
          const value = finite(kpi.data!.run[figure.key]);
          return (
            <div key={figure.key} className="review-figure" data-testid={`kpi-${figure.key}`} data-value={value ?? ""}>
              <span className="review-figure-name">{T.names[figure.key]}</span>
              <span className="review-figure-value">
                {value == null ? "–" : figure.text(value)}
                {value != null && figure.unit && <small>{figure.unit}</small>}
              </span>
            </div>
          );
        })}
      </section>

      <section className="review-holes" aria-label={T.rates}>
        <h2>
          {T.rates} <small className="muted">{T.ratesNote(rate?.display_unit ?? "")}</small>
        </h2>
        <div className="rate-plots">
          {shown.map((id) => (
            <RatePlot key={id} runId={runId} holeId={id} figures={byHole.get(id)} depth_m={depth_m} top={top} onPeak={onPeak} />
          ))}
        </div>
        {holeIds.length > shown.length && (
          <p className="muted small" data-testid="review-more">
            {T.more(shown.length, holeIds.length)}
          </p>
        )}
      </section>
    </div>
  );
}
