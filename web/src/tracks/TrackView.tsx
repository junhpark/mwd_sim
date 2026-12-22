// The tracks of one hole on a canvas, with crosshair, zoom (wheel), pan (drag) and
// picking (click). A second canvas on top carries the crosshair and the readings, so
// that moving the mouse does not redraw the curves.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import type { Meta } from "../api/client";
import { drawCrosshair, type DrawText, drawTracks, type Scene } from "./draw";
import { frameSize, inSpan, type Layout, layoutTracks } from "./layout";
import type { TrackSet } from "./model";
import { type Domain, invert, panDomain, zoomDomain } from "./scale";

interface Props {
  set: TrackSet;
  meta: Meta;
  text: DrawText;
  cursor: number | null;
  selection: [number, number] | null;
  onCursor: (position: number) => void;
  onPick: (position: number) => void;
  resetLabel: string;
}

function prepare(canvas: HTMLCanvasElement, width: number, height: number) {
  const ratio = window.devicePixelRatio || 1;
  const w = Math.round(width * ratio);
  const h = Math.round(height * ratio);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
  }
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  return ctx;
}

/** Pixels across the main axis that the plots cover (for the browser tests). */
function plotsAcross(layout: Layout): [number, number] {
  const first = layout.boxes[0]?.plot;
  const last = layout.boxes[layout.boxes.length - 1]?.plot;
  if (!first || !last) return [0, 0];
  return layout.axis === "depth" ? [first.x, last.x + last.w] : [first.y, last.y + last.h];
}

export function TrackView({
  set,
  meta,
  text,
  cursor,
  selection,
  onCursor,
  onPick,
  resetLabel,
}: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const base = useRef<HTMLCanvasElement>(null);
  const overlay = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<{ w: number; h: number }>({ w: 0, h: 0 });
  const [view, setView] = useState<Domain>(set.extent);
  const drag = useRef<{ start: number; position: number; moved: boolean; view: Domain } | null>(
    null,
  );

  // A new hole or axis shows everything again.
  const extentKey = `${set.axis}:${set.extent[0]}:${set.extent[1]}`;
  useEffect(() => setView(set.extent), [extentKey]);

  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    // Not clientWidth and clientHeight: they are whole pixels and may be rounded up
    // (see frameSize). The observer reports the content box with its fraction, and it
    // reports once when it starts, before the first paint.
    const observer = new ResizeObserver((entries) => {
      const box = entries[entries.length - 1]?.contentRect;
      if (!box) return;
      const next = frameSize(box);
      setSize((size) => (size.w === next.w && size.h === next.h ? size : next));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const layout = useMemo(
    () => layoutTracks(set.tracks, set.axis, Math.max(320, size.w), Math.max(240, size.h)),
    [set, size],
  );
  const scene: Scene = useMemo(
    () => ({ layout, view, colors: meta.tracks.colors, text }),
    [layout, view, meta, text],
  );

  useEffect(() => {
    if (!base.current || size.w === 0) return;
    drawTracks(prepare(base.current, layout.width, layout.height), scene);
  }, [scene, layout, size.w]);

  useEffect(() => {
    if (!overlay.current || size.w === 0) return;
    const ctx = prepare(overlay.current, layout.width, layout.height);
    drawCrosshair(ctx, scene, cursor, selection);
  }, [scene, layout, cursor, selection, size.w]);

  const locate = useCallback(
    (event: { clientX: number; clientY: number }) => {
      const rect = overlay.current!.getBoundingClientRect();
      const x = event.clientX - rect.left;
      const y = event.clientY - rect.top;
      const along = layout.axis === "depth" ? y : x;
      return { x, y, along, position: invert(view, layout.span)(along) };
    },
    [layout, view],
  );

  // The wheel zooms around the pointer. React's wheel listener is passive, so the
  // page would scroll as well: listen directly.
  useEffect(() => {
    const canvas = overlay.current;
    if (!canvas) return;
    const onWheel = (event: WheelEvent) => {
      const at = locate(event);
      if (!inSpan(layout, at.x, at.y)) return;
      event.preventDefault();
      const length = set.extent[1] - set.extent[0];
      const factor = Math.exp(Math.sign(event.deltaY) * Math.min(0.5, Math.abs(event.deltaY) / 300));
      setView((current) => zoomDomain(current, at.position, factor, set.extent, length / 400));
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [layout, locate, set.extent]);

  const zoomed = view[0] !== set.extent[0] || view[1] !== set.extent[1];
  return (
    <div className="tracks-frame" ref={frame}>
      <div
        className="tracks-canvas"
        data-testid="tracks"
        data-axis={set.axis}
        data-rows={set.rows}
        data-tracks={set.tracks.map((track) => track.key).join(",")}
        data-view={`${view[0]},${view[1]}`}
        data-span={layout.span.join(",")}
        data-plots={plotsAcross(layout).join(",")}
        data-series={set.tracks
          .flatMap((track) =>
            track.type === "curve" ? track.series.map((series) => `${series.name}:${series.role}`) : [],
          )
          .join(",")}
        style={{ width: layout.width, height: layout.height }}
      >
        <canvas ref={base} />
        <canvas
          ref={overlay}
          className="tracks-overlay"
          onMouseDown={(event) => {
            const at = locate(event);
            if (!inSpan(layout, at.x, at.y)) return;
            drag.current = { start: at.along, position: at.position, moved: false, view };
          }}
          onMouseMove={(event) => {
            const at = locate(event);
            const held = drag.current;
            if (held) {
              if (Math.abs(at.along - held.start) > 3) held.moved = true;
              if (held.moved) {
                const perPixel = (held.view[1] - held.view[0]) / (layout.span[1] - layout.span[0]);
                setView(panDomain(held.view, (held.start - at.along) * perPixel, set.extent));
              }
              return;
            }
            if (inSpan(layout, at.x, at.y)) onCursor(at.position);
          }}
          onMouseUp={(event) => {
            const held = drag.current;
            drag.current = null;
            if (held && !held.moved) onPick(locate(event).position);
          }}
          onMouseLeave={() => {
            drag.current = null;
          }}
          onDoubleClick={() => setView(set.extent)}
        />
      </div>
      {zoomed && (
        <button className="btn tracks-reset" onClick={() => setView(set.extent)}>
          {resetLabel}
        </button>
      )}
    </div>
  );
}
