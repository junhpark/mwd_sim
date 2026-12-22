// Where each track goes on the canvas. Depth axis: depth runs down and the tracks lie
// side by side. Time axis: time runs right and the tracks are stacked. Pure functions.

import type { Axis, Track } from "./model";

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface TrackBox {
  track: Track;
  header: Rect; // title, unit, the reading at the crosshair
  plot: Rect;
}

export interface Layout {
  axis: Axis;
  width: number; // the canvas may be larger than the space given: the frame scrolls
  height: number;
  boxes: TrackBox[];
  scale: Rect; // the ticks of the main axis
  span: [number, number]; // pixels of the main axis that the plots cover
}

export const SIZES = {
  depth: {
    gutter: 46, // depth ticks on the left
    header: 74,
    curveMin: 78,
    band: 58,
    bandLane: 50,
    events: 112,
    qualityLane: 12,
    qualityPad: 20,
    gap: 6,
    bottom: 10,
  },
  time: {
    header: 172, // titles on the left
    axis: 30, // time ticks at the bottom
    curveMin: 62,
    depthMin: 84,
    bandLane: 22,
    events: 44,
    qualityLane: 9,
    qualityPad: 8,
    gap: 6,
    top: 8,
    right: 14,
  },
};

/**
 * The size to lay the tracks out in, from the content box of their frame.
 *
 * The box can end on a fraction of a pixel (a display scale of 125% or 150%, a width given
 * in percent). Rounded up, a layout that should just fit is a fraction of a pixel larger
 * than its frame. That brings scrollbars, which make the frame smaller, the layout follows,
 * the scrollbars go, and the frame keeps flipping between the two sizes. Rounded down, the
 * layout never overflows a frame it fits in.
 */
export function frameSize(box: { width: number; height: number }): { w: number; h: number } {
  return { w: Math.floor(box.width), h: Math.floor(box.height) };
}

function fixedSize(track: Track, axis: Axis): number | null {
  if (axis === "depth") {
    const s = SIZES.depth;
    if (track.type === "band") return s.band + (track.lanes.length - 1) * s.bandLane;
    if (track.type === "events") return s.events;
    if (track.type === "quality") return s.qualityPad + track.lanes.length * s.qualityLane;
    return null;
  }
  const s = SIZES.time;
  if (track.type === "band") return track.lanes.length * s.bandLane;
  if (track.type === "events") return s.events;
  if (track.type === "quality") return s.qualityPad + track.lanes.length * s.qualityLane;
  return null;
}

/** Lay the tracks out in `width` x `height`; if they do not fit, the layout is larger. */
export function layoutTracks(tracks: Track[], axis: Axis, width: number, height: number): Layout {
  const sizes = tracks.map((track) => fixedSize(track, axis));
  const flexible = sizes.filter((size) => size === null).length;
  const fixed = sizes.reduce<number>((sum, size) => sum + (size ?? 0), 0);

  if (axis === "depth") {
    const s = SIZES.depth;
    const gaps = Math.max(0, tracks.length - 1) * s.gap;
    const free = width - s.gutter - fixed - gaps - 1;
    const curve = Math.max(s.curveMin, flexible > 0 ? Math.floor(free / flexible) : 0);
    const top = s.header;
    const plotHeight = Math.max(120, height - top - s.bottom);
    const boxes: TrackBox[] = [];
    let x = s.gutter;
    tracks.forEach((track, i) => {
      const w = sizes[i] ?? curve;
      boxes.push({
        track,
        header: { x, y: 0, w, h: s.header },
        plot: { x, y: top, w, h: plotHeight },
      });
      x += w + s.gap;
    });
    const total = tracks.length > 0 ? x - s.gap + 1 : s.gutter;
    return {
      axis,
      width: Math.max(width, total),
      height: top + plotHeight + s.bottom,
      boxes,
      scale: { x: 0, y: top, w: s.gutter, h: plotHeight },
      span: [top, top + plotHeight],
    };
  }

  const s = SIZES.time;
  const gaps = Math.max(0, tracks.length - 1) * s.gap;
  const free = height - s.top - s.axis - fixed - gaps;
  const depthTracks = tracks.filter((t) => t.type === "curve" && t.reversed).length;
  // The depth track gets a little more room than the other curves.
  const share = flexible > 0 ? free / (flexible + 0.3 * depthTracks) : 0;
  const plotWidth = Math.max(240, width - s.header - s.right);
  const boxes: TrackBox[] = [];
  let y = s.top;
  tracks.forEach((track, i) => {
    let h = sizes[i];
    if (h == null) {
      const isDepth = track.type === "curve" && track.reversed;
      h = Math.max(isDepth ? s.depthMin : s.curveMin, Math.floor(share * (isDepth ? 1.3 : 1)));
    }
    boxes.push({
      track,
      header: { x: 0, y, w: s.header, h },
      plot: { x: s.header, y, w: plotWidth, h },
    });
    y += h + s.gap;
  });
  const bottom = tracks.length > 0 ? y - s.gap : s.top;
  return {
    axis,
    width: s.header + plotWidth + s.right,
    height: Math.max(height, bottom + s.axis),
    boxes,
    scale: { x: s.header, y: bottom, w: plotWidth, h: s.axis },
    span: [s.header, s.header + plotWidth],
  };
}

/** The box under a point of the canvas (its plot area), or null. */
export function boxAt(layout: Layout, x: number, y: number): TrackBox | null {
  for (const box of layout.boxes) {
    const r = box.plot;
    if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) return box;
  }
  return null;
}

/** Whether a point lies on the main axis span of the plots. */
export function inSpan(layout: Layout, x: number, y: number): boolean {
  const along = layout.axis === "depth" ? y : x;
  const across = layout.axis === "depth" ? x : y;
  const first = layout.boxes[0];
  const last = layout.boxes[layout.boxes.length - 1];
  if (!first || !last) return false;
  const start = layout.axis === "depth" ? first.plot.x : first.plot.y;
  const end =
    layout.axis === "depth" ? last.plot.x + last.plot.w : last.plot.y + last.plot.h;
  return along >= layout.span[0] && along <= layout.span[1] && across >= start && across <= end;
}
