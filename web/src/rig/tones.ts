// The colours of the rig models: greys and one accent (docs/PHASE5.md, design 4).
// They are not those of any manufacturer.

export const TONES = {
  dark: "#2c3138", // tracks, tyres
  mid: "#57606c", // frames
  light: "#8a93a1", // housings, beams
  pale: "#c2c9d3", // cab, rods
  glass: "#1b2027",
  accent: "#f0a63a", // the rotary head or drifter, and the lamp when it is lit
  lampOff: "#4b525d",
} as const;

export type Tone = keyof typeof TONES;
