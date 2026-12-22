// A small curve of the last stretch of simulated time, drawn on canvas.

import { useEffect, useRef } from "react";

import { quantile } from "../tracks/data";
import type { Value } from "./live";

interface Props {
  t: number[];
  values: Value[];
  window: number; // seconds shown
  color: string;
  grid: string;
}

export function Spark({ t, values, window, color, grid }: Props) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    const ratio = globalThis.devicePixelRatio || 1;
    if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, width, height);
    ctx.strokeStyle = grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, height - 0.5);
    ctx.lineTo(width, height - 0.5);
    ctx.stroke();

    const finite = Float64Array.from(values.filter((value): value is number => value != null));
    if (finite.length === 0) return;
    // The range leaves out single spikes (they run off the edge), like the log tracks do.
    let low = quantile(finite, 0.01);
    let high = quantile(finite, 0.99);
    // A flat curve stays in the middle.
    const span = Math.max((high - low) * 1.3, Math.abs(high) * 0.05, 1e-12);
    const middle = (high + low) / 2;
    low = middle - span / 2;
    high = middle + span / 2;
    const end = t[t.length - 1] ?? 0;
    const x = (time: number) => width * (1 - (end - time) / window);
    const y = (value: number) => 3 + (height - 7) * (1 - (value - low) / (high - low));
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.5;
    ctx.lineJoin = "round";
    ctx.beginPath();
    let pen = false;
    for (let i = 0; i < t.length; i++) {
      const value = values[i];
      if (value == null) {
        pen = false; // a blank breaks the line
        continue;
      }
      if (pen) ctx.lineTo(x(t[i]!), y(value));
      else ctx.moveTo(x(t[i]!), y(value));
      pen = true;
    }
    ctx.stroke();
  }, [t, values, window, color, grid]);

  return <canvas ref={ref} className="spark" />;
}
