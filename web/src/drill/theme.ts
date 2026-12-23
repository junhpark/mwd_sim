// The colours of the log tracks on the dark console (docs/PHASE5.md, design 3). The
// rules of the plots hold: commands are dashed, measured values are a blue line, and
// the truth, a black line on the light screens, is a light line here (the legend
// says so). The values are those of the .console variables in styles.css.

import type { Meta } from "../api/client";

type Colors = Meta["tracks"]["colors"];

export const CONSOLE_COLORS: Partial<Colors> = {
  measured: "#6cb2ff", // --c-measured
  truth: "#eceef2", // --c-truth
  command: "#eceef2",
  ink: "#eceef2", // --c-ink
  ink_secondary: "#aab1bd", // --c-ink-2
  grid: "#2a303a",
  axis: "#4a5261",
  surface: "#1a1e25", // --c-panel
  void: "#59616d",
  state_drill: "#2c4f76",
  state_new_depth: "#243a54",
  state_other: "#2f3540",
};

/** The description of the tracks with the colours of the console. */
export function consoleMeta(meta: Meta): Meta {
  return { ...meta, tracks: { ...meta.tracks, colors: { ...meta.tracks.colors, ...CONSOLE_COLORS } } };
}
