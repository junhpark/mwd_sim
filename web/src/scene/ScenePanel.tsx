// The 3D view with its controls and legends. The picture itself (three.js) is loaded
// when the panel is first shown.

import { Component, lazy, type ReactNode, Suspense, useEffect, useMemo, useRef, useState } from "react";

import type { Meta, Params, Schemas } from "../api/client";
import { useBytes } from "../api/resource";
import { formatNumber } from "../format";
import { S } from "../strings";
import { quantile } from "../tracks/data";
import { hexToRgb, ramp, rgbToHex, slotColor, valueColor } from "./colors";
import { boundsOf, type HoleLine, holeLine, pickLine, pointAtDepth } from "./geometry";
import { fieldArray, gridBox, gridOf, layerAt, layerCoordinate, type SectionAxis, type Vec3 } from "./grid";
import type { Rock, SceneColors, SceneHandle, ViewName } from "./Scene";

const Scene = lazy(() => import("./Scene"));

/** Where the rock grid comes from: its description and the path of a field. */
export interface RockSource {
  info: Schemas["Geology"];
  fieldPath: (name: string) => string;
  params?: Params;
}

export interface ScenePanelProps {
  meta: Meta;
  rock: RockSource | null; // null: no rock is shown
  rockNote?: string; // why no rock is shown
  paths: Schemas["Paths"] | null;
  channels?: string[];
  channel?: string | null;
  onChannel?: (name: string) => void;
  selected?: string | null;
  bitMd?: number | null;
  onPick?: (holeId: string) => void;
}

const VIEWS: ViewName[] = ["iso", "top", "south", "east"];
const FIELDS = ["unit_id", "ucs_MPa", "abrasivity", "fracture_index"];
const AXES: SectionAxis[] = [0, 1, 2];
const PICK_PX = 7;

class Guard extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    if (this.state.failed) return <div className="scene-note notice">{S.scene.noWebgl}</div>;
    return this.props.children;
  }
}

function Gradient({ stops, low, high, unit }: { stops: string[]; low: number; high: number; unit: string }) {
  return (
    <span className="legend-ramp">
      <span className="num">{formatNumber(low, 3)}</span>
      <span className="ramp" style={{ background: `linear-gradient(to right, ${stops.join(",")})` }} />
      <span className="num">{formatNumber(high, 3)}</span>
      {unit && <span className="muted">{unit}</span>}
    </span>
  );
}

export function ScenePanel(props: ScenePanelProps) {
  const { meta, rock: source, paths, selected = null, bitMd = null } = props;
  const s = S.scene;
  const palette = meta.tracks.colors;
  const [view, setView] = useState<{ name: ViewName; nonce: number }>({ name: "iso", nonce: 0 });
  const [field, setField] = useState("unit_id");
  const [follow, setFollow] = useState(true);
  const [layers, setLayers] = useState<[number, number, number] | null>(null);
  const [shown, setShown] = useState<[boolean, boolean, boolean]>([true, true, true]);
  const [hover, setHover] = useState<{ id: string; x: number; y: number } | null>(null);
  const handle = useRef<SceneHandle | null>(null);
  const frame = useRef<HTMLDivElement | null>(null);

  // ------------------------------------------------------------------- holes
  const lines = useMemo(
    () => (paths?.holes ?? []).map(holeLine).filter((line): line is HoleLine => line !== null),
    [paths],
  );
  const selectedLine = useMemo(
    () => lines.find((line) => line.holeId === selected) ?? null,
    [lines, selected],
  );
  const channel = paths?.channel ? meta.channels.find((item) => item.name === paths.channel) : null;
  const lineDomain = useMemo((): [number, number] | null => {
    if (!paths?.channel) return null;
    const all = new Float64Array(lines.reduce((n, line) => n + line.values.length, 0));
    let at = 0;
    for (const line of lines) for (const value of line.values) all[at++] = value;
    // Between the 2nd and the 98th percentile: a spike does not use up the ramp.
    const low = quantile(all, 0.02);
    const high = quantile(all, 0.98);
    return Number.isNaN(low) ? null : [low, high];
  }, [lines, paths?.channel]);
  const lineColor = useMemo(
    () => (lineDomain ? valueColor(ramp(palette.sequential), lineDomain) : null),
    [lineDomain, palette.sequential],
  );

  // -------------------------------------------------------------------- rock
  const grid = useMemo(() => gridOf(source?.info), [source?.info]);
  const fields = source?.info.fields ?? [];
  const fieldInfo = fields.find((item) => item.name === field) ?? fields[0] ?? null;
  const fieldName = fieldInfo?.name ?? null;
  const fieldBytes = useBytes(source && fieldName ? source.fieldPath(fieldName) : null, source?.params);
  const hasVoids = fields.some((item) => item.name === "is_void" && (item.max ?? 0) > 0);
  const voidBytes = useBytes(source && hasVoids ? source.fieldPath("is_void") : null, source?.params);
  const kept = useRef<Rock | null>(null);
  const rock = useMemo((): Rock | null => {
    if (!source || !grid || !fieldInfo) return null;
    if (!fieldBytes.data || (hasVoids && !voidBytes.data)) return kept.current; // while a field loads
    const cells = grid.shape[0] * grid.shape[1] * grid.shape[2];
    const values = fieldArray(fieldBytes.data, fieldInfo.dtype);
    if (values.length !== cells) return null;
    const colorOf =
      fieldInfo.name === "unit_id"
        ? slotColor(palette.categorical)
        : valueColor(ramp(palette.sequential), [fieldInfo.min ?? 0, fieldInfo.max ?? 1]);
    return {
      grid,
      field: values,
      voids: voidBytes.data ? fieldArray(voidBytes.data, "uint8") : null,
      colorOf,
      voidColor: hexToRgb(palette.void),
    };
  }, [source, grid, fieldInfo, fieldBytes.data, voidBytes.data, hasVoids, palette]);
  kept.current = source ? rock : null;

  // Sections go through the selected hole until the user moves one.
  const through = selectedLine?.points[0] ?? null;
  const layerOf = useMemo((): [number, number, number] | null => {
    if (!grid) return null;
    const middle = gridBox(grid).reduce((a, b) => a.map((v, k) => (v + b[k]!) / 2) as Vec3);
    const at = follow && through ? through : middle;
    const base: [number, number, number] = [layerAt(grid, 0, at[0]), layerAt(grid, 1, at[1]), 0];
    if (!follow && layers) return layers.map((v, k) => Math.min(grid.shape[k]! - 1, v)) as typeof base;
    return base;
  }, [grid, follow, through, layers]);
  const sections = useMemo(
    () => (layerOf ? AXES.filter((axis) => shown[axis]).map((axis) => ({ axis, index: layerOf[axis] })) : []),
    [layerOf, shown],
  );

  // ------------------------------------------------------------------ bounds
  const bounds = useMemo((): [Vec3, Vec3] | null => {
    const points: Vec3[] = lines.flatMap((line) => [line.points[0]!, line.points[line.points.length - 1]!]);
    if (grid) points.push(...gridBox(grid));
    const found = boundsOf(points);
    if (!found) return null;
    // A fan or a single hole has no width: give the box some.
    const span = Math.max(...found[1].map((v, k) => v - found[0][k]!), 1);
    return [
      found[0].map((v, k) => (found[1][k]! - v < span * 0.02 ? v - span * 0.05 : v)) as Vec3,
      found[1].map((v, k) => (v - found[0][k]! < span * 0.02 ? v + span * 0.05 : v)) as Vec3,
    ];
  }, [lines, grid]);

  const bit = useMemo(
    () => (selectedLine && bitMd != null ? pointAtDepth(selectedLine, bitMd) : null),
    [selectedLine, bitMd],
  );

  const colors = useMemo(
    (): SceneColors => ({
      ink: palette.ink,
      axis: palette.axis,
      surface: palette.surface,
      bit: palette.bottom,
      line: palette.measured,
      blank: palette.grid,
      structures: {
        fracture_zone: palette.categorical[7 % palette.categorical.length]!,
        joint: palette.categorical[6 % palette.categorical.length]!,
        thin_layer: palette.categorical[5 % palette.categorical.length]!,
        void: palette.ink_secondary,
      },
    }),
    [palette],
  );

  // ----------------------------------------------------------------- picking
  const holeAt = (event: { clientX: number; clientY: number }) => {
    const box = frame.current?.getBoundingClientRect();
    const project = handle.current?.project;
    if (!box || !project) return null;
    const screen = lines.map((line) => {
      // Every fourth point is enough for a line that is nearly straight.
      const xy: number[] = [];
      const last = line.points.length - 1;
      for (let i = 0; i <= last; i = i === last ? i + 1 : Math.min(last, i + 4)) {
        const at = project(line.points[i]!);
        xy.push(at ? at[0] : Number.NaN, at ? at[1] : Number.NaN);
      }
      return { id: line.holeId, xy };
    });
    const x = event.clientX - box.left;
    const y = event.clientY - box.top;
    const id = pickLine(screen, x, y, PICK_PX);
    return id ? { id, x, y } : null;
  };
  const down = useRef<[number, number] | null>(null);

  // For the browser tests: where a hole lies on the screen.
  useEffect(() => {
    const element = frame.current as (HTMLDivElement & { holePoint?: unknown }) | null;
    if (!element) return;
    element.holePoint = (holeId: string, share = 0.5) => {
      const line = lines.find((item) => item.holeId === holeId);
      const box = element.getBoundingClientRect();
      const at = line && handle.current?.project(line.points[Math.round((line.points.length - 1) * share)]!);
      return at ? [box.left + at[0], box.top + at[1]] : null;
    };
  }, [lines]);

  const structures = source?.info.structures ?? [];
  const structureTypes = [...new Set(structures.map((item) => item.type))];
  const unit = channel?.display_unit ?? "";
  const shownValue = (value: number) => value * (channel?.factor ?? 1) + (channel?.offset ?? 0);
  const ready = bounds !== null;

  return (
    <div
      className="scene"
      data-testid="scene"
      data-rock={rock ? "1" : "0"}
      data-holes={lines.length}
      data-selected={selectedLine?.holeId ?? ""}
      data-view={view.name}
      data-field={rock ? (fieldName ?? "") : ""}
      data-bit={bit ? bit.map((v) => v.toFixed(3)).join(",") : ""}
    >
      <div className="scene-legend" data-testid="scene-legend">
        {rock && fieldInfo && (
          <div>
            <span className="legend-title">
              {s.legendRock} · {s.fields[fieldInfo.name] ?? fieldInfo.name}
            </span>
            {fieldInfo.name === "unit_id" ? (
              (source?.info.unit_names ?? []).map((name, id) => (
                <span className="legend-item" key={name}>
                  <i style={{ background: rgbToHex(slotColor(palette.categorical)(id)) }} />
                  {name}
                </span>
              ))
            ) : (
              <Gradient
                stops={palette.sequential}
                low={fieldInfo.min ?? 0}
                high={fieldInfo.max ?? 1}
                unit={s.fieldUnits[fieldInfo.name] ?? ""}
              />
            )}
            {hasVoids && (
              <span className="legend-item">
                <i className="outlined" style={{ background: palette.void }} />
                {s.voidCell}
              </span>
            )}
          </div>
        )}
        {rock && structureTypes.length > 0 && (
          <div>
            <span className="legend-title">{s.legendStructures}</span>
            {structureTypes.map((type) => (
              <span className="legend-item" key={type}>
                <i style={{ background: colors.structures[type] ?? colors.ink, opacity: 0.55 }} />
                {s.structures[type] ?? type}
              </span>
            ))}
          </div>
        )}
        {lines.length > 0 && (
          <div>
            <span className="legend-title">
              {s.legendHoles} · {channel ? channel.meaning || channel.name : s.holeMeasured}
            </span>
            {lineDomain ? (
              <Gradient
                stops={palette.sequential}
                low={shownValue(lineDomain[0])}
                high={shownValue(lineDomain[1])}
                unit={unit}
              />
            ) : (
              <span className="legend-item">
                <i style={{ background: colors.line }} />
                {s.holeMeasured}
              </span>
            )}
            {bit && (
              <span className="legend-item">
                <i className="dot" style={{ background: colors.bit }} />
                {s.bit}
              </span>
            )}
          </div>
        )}
      </div>
      <div
        className={hover ? "scene-frame picking" : "scene-frame"}
        ref={frame}
        data-testid="scene-frame"
        onPointerDown={(event) => (down.current = [event.clientX, event.clientY])}
        onPointerMove={(event) => {
          if (event.buttons === 0) setHover(holeAt(event));
        }}
        onPointerLeave={() => setHover(null)}
        onClick={(event) => {
          const [x, y] = down.current ?? [event.clientX, event.clientY];
          if (Math.hypot(event.clientX - x, event.clientY - y) > 4) return; // the view was turned
          const found = holeAt(event);
          if (found) props.onPick?.(found.id);
        }}
      >
        {ready ? (
          <Guard>
            <Suspense fallback={<div className="scene-note muted">{s.loading}</div>}>
              <Scene
                bounds={bounds}
                rock={rock}
                sections={sections}
                structures={rock ? structures : []}
                lines={lines}
                lineColor={lineColor}
                selected={selected}
                bit={bit}
                view={view}
                colors={colors}
                axisLabels={s.axes}
                handle={handle}
              />
            </Suspense>
          </Guard>
        ) : (
          <div className="scene-note muted">{paths ? s.noPositions : S.common.loading}</div>
        )}
        {hover && (
          <span className="scene-tip" style={{ left: hover.x + 12, top: hover.y + 10 }}>
            {hover.id}
          </span>
        )}
        <div className="scene-views" role="group" aria-label={s.viewsLabel}>
          {VIEWS.map((name) => (
            <button
              key={name}
              className={view.name === name ? "btn on" : "btn"}
              data-testid={`view-${name}`}
              onClick={(event) => {
                event.stopPropagation();
                setView((old) => ({ name, nonce: old.nonce + 1 }));
              }}
            >
              {s.views[name]}
            </button>
          ))}
        </div>
      </div>

      <div className="scene-controls">
        {props.channels && props.channels.length > 0 && (
          <label className="field-inline">
            {s.holeColor}
            <select
              data-testid="path-channel"
              value={props.channel ?? ""}
              onChange={(event) => props.onChannel?.(event.target.value)}
            >
              {props.channels.map((name) => {
                const item = meta.channels.find((entry) => entry.name === name);
                return (
                  <option key={name} value={name}>
                    {item?.meaning || name}
                  </option>
                );
              })}
            </select>
          </label>
        )}
        {source && grid && layerOf ? (
          <>
            <label className="field-inline">
              {s.rockField}
              <select data-testid="rock-field" value={fieldName ?? ""} onChange={(event) => setField(event.target.value)}>
                {FIELDS.filter((name) => fields.some((item) => item.name === name)).map((name) => (
                  <option key={name} value={name}>
                    {s.fields[name] ?? name}
                  </option>
                ))}
              </select>
            </label>
            <div className="scene-sections">
              <span>{s.sections}</span>
              {AXES.map((axis) => (
                <label key={axis} className="section-slider">
                  <input
                    type="checkbox"
                    checked={shown[axis]}
                    aria-label={`${s.sections} ${s.sectionAxes[axis]}`}
                    onChange={(event) =>
                      setShown((old) => old.map((v, k) => (k === axis ? event.target.checked : v)) as typeof old)
                    }
                  />
                  {s.sectionAxes[axis]}
                  <input
                    type="range"
                    data-testid={`section-${axis}`}
                    min={0}
                    max={grid.shape[axis] - 1}
                    value={layerOf[axis]}
                    disabled={!shown[axis]}
                    onChange={(event) => {
                      const next = [...layerOf] as [number, number, number];
                      next[axis] = Number(event.target.value);
                      setLayers(next);
                      setFollow(false);
                    }}
                  />
                  <span className="num small">{formatNumber(layerCoordinate(grid, axis, layerOf[axis]), 4)} m</span>
                </label>
              ))}
              <label className="check small">
                <input type="checkbox" checked={follow} onChange={(event) => setFollow(event.target.checked)} />
                {s.follow}
              </label>
            </div>
          </>
        ) : (
          props.rockNote && <span className="muted small" data-testid="rock-note">{props.rockNote}</span>
        )}
      </div>
    </div>
  );
}
