// Drawing of the tracks on a canvas. Colours come from the server (/api/meta): the
// same as the check plots of io/plots.py — commands dashed, measured values in the
// series colour, truth values in ink.

import type { Meta } from "../api/client";
import { lowerBound, thin } from "./data";
import type { Layout, Rect, TrackBox } from "./layout";
import {
  type BandTrack,
  type CurveTrack,
  type EventTrack,
  type QualityTrack,
  readings,
  segmentAt,
  type Series,
} from "./model";
import { type Domain, linear, tickLabel, ticks } from "./scale";

export type Colors = Meta["tracks"]["colors"];

export interface DrawText {
  eventLabel: (type: string) => string;
  axisTitle: string; // "깊이 (m)" or "시간 (s)"
  roleLabel: Record<string, string>;
  blank: string;
  withheld: string;
}

export interface Scene {
  layout: Layout;
  view: Domain; // window of the main axis that is shown
  colors: Colors;
  text: DrawText;
}

const FONT = '11px "Pretendard", "Noto Sans KR", system-ui, sans-serif';
const FONT_BOLD = '600 11.5px "Pretendard", "Noto Sans KR", system-ui, sans-serif';
const FONT_SMALL = '10px "Pretendard", "Noto Sans KR", system-ui, sans-serif';

/** Colour of a series by its role. A prediction takes a categorical slot (3rd on). */
export function seriesColor(series: { role: string; slot?: number }, colors: Colors): string {
  switch (series.role) {
    case "measured":
      return colors.measured;
    case "truth":
      return colors.truth;
    case "command":
      return colors.command;
    case "bottom":
      return colors.bottom;
    default: {
      const slots = colors.categorical;
      return slots[2 + ((series.slot ?? 0) % (slots.length - 2))]!;
    }
  }
}

function mainScale(scene: Scene): (position: number) => number {
  return linear(scene.view, scene.layout.span);
}

function clip(ctx: CanvasRenderingContext2D, r: Rect, draw: () => void): void {
  ctx.save();
  ctx.beginPath();
  ctx.rect(r.x, r.y, r.w, r.h);
  ctx.clip();
  draw();
  ctx.restore();
}

function fit(ctx: CanvasRenderingContext2D, text: string, width: number): string {
  if (ctx.measureText(text).width <= width) return text;
  let cut = text;
  while (cut.length > 1 && ctx.measureText(`${cut}…`).width > width) cut = cut.slice(0, -1);
  return cut.length > 1 ? `${cut}…` : "";
}

function pixel(value: number): number {
  return Math.round(value) + 0.5;
}

// ---------------------------------------------------------------------- curves

function drawSeries(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  box: TrackBox,
  track: CurveTrack,
  series: Series,
): void {
  const depth = scene.layout.axis === "depth";
  const main = mainScale(scene);
  const r = box.plot;
  const valueRange: Domain = depth
    ? [r.x + 4, r.x + r.w - 4]
    : track.reversed
      ? [r.y + 4, r.y + r.h - 4]
      : [r.y + r.h - 4, r.y + 4];
  const value = linear(track.domain, valueRange);
  const color = seriesColor(series, scene.colors);
  const point = (m: number, v: number): [number, number] => (depth ? [v, m] : [m, v]);
  const geometry = series.geometry;

  // Band of a prediction (lower to upper), under its line.
  if (series.lower && series.upper && geometry.kind === "steps") {
    ctx.fillStyle = color;
    ctx.globalAlpha = 0.18;
    for (let i = 0; i < series.values.length; i++) {
      const lo = series.lower[i]!;
      const hi = series.upper[i]!;
      if (Number.isNaN(lo) || Number.isNaN(hi)) continue;
      const a = main(geometry.from[i]!);
      const b = main(geometry.to[i]!);
      const [x0, y0] = point(a, value(lo));
      const [x1, y1] = point(b, value(hi));
      ctx.fillRect(Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0));
    }
    ctx.globalAlpha = 1;
  }
  // Rows where a prediction was withheld: a hatched strip across the track.
  if (series.notes && geometry.kind === "steps") {
    ctx.strokeStyle = scene.colors.axis;
    ctx.lineWidth = 1;
    for (let i = 0; i < series.notes.length; i++) {
      if (!series.notes[i]) continue;
      const a = main(geometry.from[i]!);
      const b = main(geometry.to[i]!);
      const [x0, y0] = depth ? [r.x, a] : [a, r.y];
      const [w, h] = depth ? [r.w, b - a] : [b - a, r.h];
      ctx.save();
      ctx.beginPath();
      ctx.rect(x0, y0, w, h);
      ctx.clip();
      ctx.beginPath();
      for (let k = -h; k < w + h; k += 6) {
        ctx.moveTo(x0 + k, y0 + h);
        ctx.lineTo(x0 + k + h, y0);
      }
      ctx.stroke();
      ctx.restore();
    }
  }

  ctx.strokeStyle = color;
  // The measured line is the widest: a truth line that lies on it leaves it visible.
  ctx.lineWidth =
    series.role === "measured" ? 2.4 : series.role === "bottom" || series.role === "variant" ? 1.8 : 1.1;
  ctx.setLineDash(series.role === "command" ? [5, 3] : []);
  ctx.lineJoin = "round";
  ctx.beginPath();
  let open = false;
  if (geometry.kind === "steps") {
    let lastPass = Number.NaN;
    let lastEnd = Number.NaN;
    for (let i = 0; i < series.values.length; i++) {
      const v = series.values[i]!;
      const from = geometry.from[i]!;
      const to = geometry.to[i]!;
      if (Number.isNaN(v)) {
        open = false;
        continue;
      }
      // A new pass, or a gap in depth, starts a new line.
      if (open && (geometry.pass[i] !== lastPass || Math.abs(from - lastEnd) > 1e-6)) open = false;
      const [x0, y0] = point(main(from), value(v));
      const [x1, y1] = point(main(to), value(v));
      if (open) ctx.lineTo(x0, y0);
      else ctx.moveTo(x0, y0);
      ctx.lineTo(x1, y1);
      open = true;
      lastPass = geometry.pass[i]!;
      lastEnd = to;
    }
  } else {
    const at = geometry.at;
    const start = Math.max(0, lowerBound(at, scene.view[0]) - 1);
    const end = Math.min(at.length, lowerBound(at, scene.view[1]) + 1);
    const kept = thin(at, series.values, start, end, (p) => Math.floor(main(p)));
    let lastPass = Number.NaN;
    for (const i of kept) {
      const v = series.values[i]!;
      if (Number.isNaN(v) || geometry.pass[i] !== lastPass) open = false;
      lastPass = geometry.pass[i]!;
      if (Number.isNaN(v)) continue;
      const [x, y] = point(main(at[i]!), value(v));
      if (open) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
      open = true;
    }
  }
  ctx.stroke();
  ctx.setLineDash([]);
}

function drawCurve(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  box: TrackBox,
  track: CurveTrack,
): void {
  const depth = scene.layout.axis === "depth";
  const r = box.plot;
  const { colors } = scene;
  ctx.fillStyle = colors.surface;
  ctx.fillRect(r.x, r.y, r.w, r.h);

  // Grid of the value axis and its tick labels.
  const count = depth ? Math.max(2, Math.floor(r.w / 46)) : Math.max(2, Math.floor(r.h / 20));
  const values = ticks(track.domain, count);
  const step = values.length > 1 ? values[1]! - values[0]! : 1;
  const valueRange: Domain = depth
    ? [r.x + 4, r.x + r.w - 4]
    : track.reversed
      ? [r.y + 4, r.y + r.h - 4]
      : [r.y + r.h - 4, r.y + 4];
  const value = linear(track.domain, valueRange);
  ctx.strokeStyle = colors.grid;
  ctx.lineWidth = 1;
  ctx.font = FONT_SMALL;
  ctx.fillStyle = colors.ink_secondary;
  ctx.beginPath();
  for (const tick of values) {
    const p = pixel(value(tick));
    if (depth) {
      ctx.moveTo(p, r.y);
      ctx.lineTo(p, r.y + r.h);
    } else {
      ctx.moveTo(r.x, p);
      ctx.lineTo(r.x + r.w, p);
    }
  }
  ctx.stroke();
  if (depth) {
    // Tick labels sit in the header, just above the plot.
    ctx.textBaseline = "bottom";
    values.forEach((tick, i) => {
      const label = tickLabel(tick, step);
      const width = ctx.measureText(label).width;
      const x = value(tick);
      // Every other label is dropped when they would touch.
      if (values.length * (width + 6) > r.w && i % 2 === 1) return;
      ctx.textAlign = x - width / 2 < r.x ? "left" : x + width / 2 > r.x + r.w ? "right" : "center";
      ctx.fillText(label, Math.max(r.x, Math.min(r.x + r.w, x)), r.y - 3);
    });
  } else {
    ctx.textBaseline = "middle";
    ctx.textAlign = "right";
    for (const tick of values) {
      const y = value(tick);
      if (y < r.y + 5 || y > r.y + r.h - 5) continue;
      ctx.fillText(tickLabel(tick, step), r.x - 5, y);
    }
  }

  clip(ctx, r, () => {
    // Truth and commands lie on top of the measured line, as in the check plots.
    const order = ["prediction", "bottom", "measured", "truth", "command"];
    const sorted = [...track.series].sort((a, b) => order.indexOf(a.role) - order.indexOf(b.role));
    for (const series of sorted) drawSeries(ctx, scene, box, track, series);
  });
  ctx.strokeStyle = colors.axis;
  ctx.lineWidth = 1;
  ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
}

// ----------------------------------------------------------------------- bands

function drawBand(ctx: CanvasRenderingContext2D, scene: Scene, box: TrackBox, track: BandTrack) {
  const depth = scene.layout.axis === "depth";
  const main = mainScale(scene);
  const r = box.plot;
  const { colors } = scene;
  const lanes = track.lanes.length;
  ctx.fillStyle = colors.surface;
  ctx.fillRect(r.x, r.y, r.w, r.h);
  clip(ctx, r, () => {
    track.lanes.forEach((lane, index) => {
      const across = (depth ? r.w : r.h) / lanes;
      const offset = (depth ? r.x : r.y) + index * across;
      for (const segment of lane.segments) {
        const a = main(segment.from);
        const b = main(segment.to);
        if (b < scene.layout.span[0] || a > scene.layout.span[1]) continue;
        const length = Math.max(1, b - a);
        ctx.fillStyle = segment.color;
        // A hairline of surface separates neighbours.
        if (depth) ctx.fillRect(offset + 1, a, across - 2, Math.max(1, length - 1));
        else ctx.fillRect(a, offset + 1, Math.max(1, length - 1), across - 2);
        ctx.font = FONT_SMALL;
        ctx.fillStyle = colors.ink;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        const visibleA = Math.max(a, scene.layout.span[0]);
        const visibleB = Math.min(b, scene.layout.span[1]);
        const middle = (visibleA + visibleB) / 2;
        if (depth) {
          if (visibleB - visibleA >= 13) {
            const label = fit(ctx, segment.name, across - 6);
            if (label) ctx.fillText(label, offset + across / 2, middle);
          }
        } else {
          const label = fit(ctx, segment.name, visibleB - visibleA - 6);
          if (label) ctx.fillText(label, middle, offset + across / 2);
        }
      }
    });
  });
  ctx.strokeStyle = colors.axis;
  ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
}

// ---------------------------------------------------------------------- events

function drawEvents(ctx: CanvasRenderingContext2D, scene: Scene, box: TrackBox, track: EventTrack) {
  const depth = scene.layout.axis === "depth";
  const main = mainScale(scene);
  const r = box.plot;
  const { colors } = scene;
  ctx.fillStyle = colors.surface;
  ctx.fillRect(r.x, r.y, r.w, r.h);
  clip(ctx, r, () => {
    ctx.font = FONT_SMALL;
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    // Measured events and truth events each keep to their side (or row).
    const lastLabelEnd = [-Infinity, -Infinity];
    // The same label is not repeated close by (a run of sensor faults, say).
    const lastOfType = new Map<string, number>();
    const repeat = 70;
    for (const item of [...track.items].sort((a, b) => a.from - b.from)) {
      const a = main(item.from);
      const b = main(item.to);
      if (b < scene.layout.span[0] - 2 || a > scene.layout.span[1] + 2) continue;
      const lane = item.truth ? 1 : 0;
      const label = scene.text.eventLabel(item.type);
      ctx.strokeStyle = item.truth ? colors.truth : colors.ink_secondary;
      ctx.fillStyle = colors.ink;
      if (depth) {
        const x = r.x + 6 + lane * (r.w / 2);
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(x, a);
        ctx.lineTo(x, Math.max(b, a + 1));
        ctx.stroke();
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(x - 4, pixel(a));
        ctx.lineTo(x + 5, pixel(a));
        ctx.stroke();
        const key = `${lane}:${item.type}`;
        if (a - lastLabelEnd[lane]! >= 11 && a - (lastOfType.get(key) ?? -Infinity) >= repeat) {
          const shown = fit(ctx, label, r.w / 2 - 9);
          if (shown) {
            ctx.fillText(shown, x + 7, Math.max(r.y + 6, a + 5));
            lastLabelEnd[lane] = a;
            lastOfType.set(key, a);
          }
        }
      } else {
        const y = r.y + 10 + lane * (r.h / 2);
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(a, y);
        ctx.lineTo(Math.max(b, a + 1), y);
        ctx.stroke();
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(pixel(a), y - 5);
        ctx.lineTo(pixel(a), y + 5);
        ctx.stroke();
        const width = ctx.measureText(label).width;
        const labelY = r.h >= 40 && !track.items.some((i) => i.truth) ? y + 14 : y;
        const labelX = labelY === y ? Math.max(b, a + 1) + 4 : a;
        const key = `${lane}:${item.type}`;
        if (
          labelX > lastLabelEnd[lane]! + 4 &&
          labelX - (lastOfType.get(key) ?? -Infinity) >= repeat
        ) {
          ctx.fillText(label, labelX, labelY);
          lastLabelEnd[lane] = labelX + width;
          lastOfType.set(key, labelX);
        }
      }
    }
  });
  ctx.strokeStyle = colors.axis;
  ctx.lineWidth = 1;
  ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
}

// --------------------------------------------------------------------- quality

function drawQuality(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  box: TrackBox,
  track: QualityTrack,
) {
  const depth = scene.layout.axis === "depth";
  const main = mainScale(scene);
  const r = box.plot;
  const { colors } = scene;
  ctx.fillStyle = colors.surface;
  ctx.fillRect(r.x, r.y, r.w, r.h);
  const lanes = track.lanes.length;
  const across = ((depth ? r.w : r.h) - 6) / lanes;
  clip(ctx, r, () => {
    track.lanes.forEach((lane, index) => {
      const offset = (depth ? r.x : r.y) + 3 + index * across;
      ctx.fillStyle = colors.ink_secondary;
      for (const [from, to] of lane.segments) {
        const a = main(from);
        const b = Math.max(main(to), a + 1);
        if (depth) ctx.fillRect(offset + 1, a, Math.max(2, across - 3), b - a);
        else ctx.fillRect(a, offset + 1, b - a, Math.max(2, across - 3));
      }
    });
  });
  ctx.strokeStyle = colors.axis;
  ctx.lineWidth = 1;
  ctx.strokeRect(r.x + 0.5, r.y + 0.5, r.w - 1, r.h - 1);
}

// --------------------------------------------------------------- headers, axis

function drawHeader(ctx: CanvasRenderingContext2D, scene: Scene, box: TrackBox): void {
  const { colors } = scene;
  const h = box.header;
  const track = box.track;
  const unit = track.type === "curve" && track.unit ? track.unit : "";
  ctx.textBaseline = "top";
  ctx.textAlign = "left";
  ctx.font = FONT_BOLD;
  ctx.fillStyle = colors.ink;
  if (scene.layout.axis === "depth") {
    ctx.fillText(fit(ctx, track.title, h.w - 2), h.x + 1, h.y + 4);
    ctx.font = FONT_SMALL;
    ctx.fillStyle = colors.ink_secondary;
    if (unit) ctx.fillText(fit(ctx, unit, h.w - 2), h.x + 1, h.y + 19);
  } else {
    ctx.fillText(fit(ctx, track.title, h.w - 46), h.x + 12, h.y + (h.h < 30 ? (h.h - 12) / 2 : 4));
    ctx.font = FONT_SMALL;
    ctx.fillStyle = colors.ink_secondary;
    if (unit && h.h >= 30) ctx.fillText(unit, h.x + 12, h.y + 19);
    if (track.type === "band" && track.lanes.length > 1) {
      // Names of the lanes (measured, truth) at the right edge of the header.
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      track.lanes.forEach((lane, i) => {
        const laneH = h.h / track.lanes.length;
        ctx.fillText(lane.label, h.x + h.w - 8, h.y + laneH * (i + 0.5));
      });
    }
  }
}

/** Is a colour ("#rrggbb") nearer to black than to white? */
export function isDark(color: string): boolean {
  const value = Number.parseInt(color.slice(1), 16);
  return 0.299 * ((value >> 16) & 255) + 0.587 * ((value >> 8) & 255) + 0.114 * (value & 255) < 128;
}

function drawMainAxis(ctx: CanvasRenderingContext2D, scene: Scene): void {
  const { layout, colors, view } = scene;
  const main = mainScale(scene);
  const depth = layout.axis === "depth";
  const length = layout.span[1] - layout.span[0];
  const values = ticks(view, Math.max(2, Math.floor(length / (depth ? 56 : 90))));
  const step = values.length > 1 ? values[1]! - values[0]! : 1;
  ctx.font = FONT;
  ctx.fillStyle = colors.ink_secondary;
  ctx.strokeStyle = colors.grid;
  ctx.lineWidth = 1;
  // Grid lines of the main axis run through every curve track.
  ctx.beginPath();
  for (const box of layout.boxes) {
    if (box.track.type !== "curve") continue;
    const r = box.plot;
    for (const tick of values) {
      const p = pixel(main(tick));
      if (depth) {
        ctx.moveTo(r.x, p);
        ctx.lineTo(r.x + r.w, p);
      } else {
        ctx.moveTo(p, r.y);
        ctx.lineTo(p, r.y + r.h);
      }
    }
  }
  // Over the curves without hiding them: darker on a light surface, lighter on a dark one.
  ctx.globalCompositeOperation = isDark(colors.surface) ? "screen" : "multiply";
  ctx.stroke();
  ctx.globalCompositeOperation = "source-over";
  if (depth) {
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    for (const tick of values) {
      ctx.fillText(tickLabel(tick, step), layout.scale.x + layout.scale.w - 8, main(tick));
    }
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.font = FONT_SMALL;
    ctx.fillText(scene.text.axisTitle, 4, 4);
  } else {
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (const tick of values) ctx.fillText(tickLabel(tick, step), main(tick), layout.scale.y + 6);
    ctx.textAlign = "right";
    ctx.font = FONT_SMALL;
    ctx.fillText(scene.text.axisTitle, layout.scale.x - 8, layout.scale.y + 7);
  }
}

/** Draw every track. The canvas is scaled for the device before this is called. */
export function drawTracks(ctx: CanvasRenderingContext2D, scene: Scene): void {
  const { layout } = scene;
  ctx.clearRect(0, 0, layout.width, layout.height);
  for (const box of layout.boxes) {
    const track = box.track;
    if (track.type === "curve") drawCurve(ctx, scene, box, track);
    else if (track.type === "band") drawBand(ctx, scene, box, track);
    else if (track.type === "events") drawEvents(ctx, scene, box, track);
    else drawQuality(ctx, scene, box, track);
    drawHeader(ctx, scene, box);
  }
  drawMainAxis(ctx, scene);
}

// ------------------------------------------------------------------- crosshair

function formatReading(value: number): string {
  if (!Number.isFinite(value)) return "";
  const magnitude = Math.abs(value);
  if (magnitude !== 0 && (magnitude >= 1e5 || magnitude < 1e-3)) return value.toExponential(2);
  return String(Number(value.toPrecision(4)));
}

/** The crosshair, the marks on the curves and the readings in the headers. */
export function drawCrosshair(
  ctx: CanvasRenderingContext2D,
  scene: Scene,
  cursor: number | null,
  selection: [number, number] | null,
): void {
  const { layout, colors, view } = scene;
  ctx.clearRect(0, 0, layout.width, layout.height);
  const main = mainScale(scene);
  const depth = layout.axis === "depth";
  const first = layout.boxes[0];
  const last = layout.boxes[layout.boxes.length - 1];
  if (!first || !last) return;
  const acrossStart = depth ? first.plot.x : first.plot.y;
  const acrossEnd = depth ? last.plot.x + last.plot.w : last.plot.y + last.plot.h;

  if (selection) {
    // The chosen interval: a soft band across all tracks.
    const a = Math.max(layout.span[0], main(selection[0]));
    const b = Math.min(layout.span[1], main(selection[1]));
    if (b > a - 1) {
      ctx.fillStyle = "rgba(37, 125, 224, 0.13)";
      ctx.strokeStyle = colors.measured;
      ctx.lineWidth = 1;
      const size = Math.max(2, b - a);
      if (depth) {
        ctx.fillRect(acrossStart, a, acrossEnd - acrossStart, size);
        ctx.strokeRect(acrossStart + 0.5, pixel(a), acrossEnd - acrossStart - 1, size);
      } else {
        ctx.fillRect(a, acrossStart, size, acrossEnd - acrossStart);
        ctx.strokeRect(pixel(a), acrossStart + 0.5, size, acrossEnd - acrossStart - 1);
      }
    }
  }
  if (cursor == null || cursor < view[0] || cursor > view[1]) return;

  const p = pixel(main(cursor));
  ctx.strokeStyle = colors.ink;
  ctx.lineWidth = 1;
  ctx.beginPath();
  if (depth) {
    ctx.moveTo(acrossStart, p);
    ctx.lineTo(acrossEnd, p);
  } else {
    ctx.moveTo(p, acrossStart);
    ctx.lineTo(p, acrossEnd);
  }
  ctx.stroke();

  // Position of the crosshair on the main axis.
  const label = `${formatReading(cursor)}`;
  ctx.font = FONT_BOLD;
  const width = ctx.measureText(label).width + 10;
  ctx.fillStyle = colors.ink;
  if (depth) {
    ctx.fillRect(layout.scale.x + layout.scale.w - width - 2, p - 9, width, 18);
    ctx.fillStyle = colors.surface;
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText(label, layout.scale.x + layout.scale.w - 7, p);
  } else {
    const x = Math.min(Math.max(p - width / 2, layout.span[0]), layout.span[1] - width);
    ctx.fillRect(x, layout.scale.y + 3, width, 18);
    ctx.fillStyle = colors.surface;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(label, x + width / 2, layout.scale.y + 12);
  }

  for (const box of layout.boxes) {
    const track = box.track;
    const h = box.header;
    const lines: { color: string | null; text: string; dashed?: boolean }[] = [];
    if (track.type === "curve") {
      const r = box.plot;
      const valueRange: Domain = depth
        ? [r.x + 4, r.x + r.w - 4]
        : track.reversed
          ? [r.y + 4, r.y + r.h - 4]
          : [r.y + r.h - 4, r.y + 4];
      const value = linear(track.domain, valueRange);
      for (const reading of readings(track, cursor)) {
        const color = seriesColor(reading, colors);
        if (Number.isFinite(reading.value)) {
          const v = value(reading.value);
          const [x, y] = depth ? [v, p] : [p, v];
          if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) {
            ctx.beginPath();
            ctx.arc(x, y, 4, 0, Math.PI * 2);
            ctx.fillStyle = color;
            ctx.fill();
            ctx.strokeStyle = colors.surface;
            ctx.lineWidth = 2;
            ctx.stroke();
          }
        }
        const text = reading.note
          ? `${scene.text.withheld}: ${reading.note}`
          : Number.isFinite(reading.value)
            ? formatReading(reading.value)
            : scene.text.blank;
        lines.push({ color, text, dashed: reading.role === "command" });
      }
    } else if (track.type === "band") {
      for (const lane of track.lanes) {
        const segment = segmentAt(lane.segments, cursor);
        if (segment) lines.push({ color: segment.color, text: segment.name });
      }
    } else if (track.type === "quality") {
      const set = track.lanes.filter((lane) =>
        lane.segments.some(([from, to]) => cursor >= from && cursor <= to),
      );
      if (set.length > 0) {
        lines.push({ color: null, text: set.map((lane) => lane.bit.name).join(", ") });
      }
    } else {
      const hit = track.items.filter((item) => cursor >= item.from && cursor <= item.to);
      for (const item of hit.slice(0, 2)) {
        lines.push({ color: null, text: scene.text.eventLabel(item.type) });
      }
    }
    if (lines.length === 0) continue;

    // Readings: in the header, each with a swatch of its series. Text stays in ink.
    ctx.font = FONT;
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    if (depth) {
      const shown = lines.slice(0, 2);
      shown.forEach((line, i) => {
        const y = h.y + 37 + i * 12;
        swatch(ctx, line, h.x + 2, y);
        ctx.fillStyle = colors.ink;
        ctx.fillText(fit(ctx, line.text, h.w - 14), h.x + (line.color ? 13 : 1), y);
      });
    } else {
      const rowsFit = Math.max(1, Math.floor((h.h - (h.h >= 44 ? 30 : 0)) / 12));
      const shown = lines.slice(0, rowsFit);
      const stacked = h.h >= 44;
      shown.forEach((line, i) => {
        const y = stacked ? h.y + 37 + i * 12 : h.y + h.h / 2;
        const x = stacked ? h.x + 12 : h.x + 84 + i * 40;
        swatch(ctx, line, x, y);
        ctx.fillStyle = colors.ink;
        ctx.fillText(fit(ctx, line.text, h.w - (x - h.x) - 46), x + (line.color ? 11 : 0), y);
      });
    }
  }
}

function swatch(
  ctx: CanvasRenderingContext2D,
  line: { color: string | null; dashed?: boolean },
  x: number,
  y: number,
): void {
  if (!line.color) return;
  ctx.strokeStyle = line.color;
  ctx.lineWidth = 2.5;
  ctx.setLineDash(line.dashed ? [3, 2] : []);
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x + 8, y);
  ctx.stroke();
  ctx.setLineDash([]);
}
