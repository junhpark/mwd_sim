// Colours of the 3D view as plain numbers: the ramps and slots come from the server
// (`meta.tracks.colors`), this module only interpolates and looks up.

export type RGB = [number, number, number]; // 0..255, sRGB

export function hexToRgb(hex: string): RGB {
  const text = hex.replace("#", "");
  const full = text.length === 3 ? [...text].map((c) => c + c).join("") : text;
  const value = Number.parseInt(full, 16);
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255];
}

export function rgbToHex([r, g, b]: RGB): string {
  return `#${[r, g, b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;
}

/** A ramp over 0..1 through the given stops, linear between neighbours. */
export function ramp(stops: string[]): (t: number) => RGB {
  const colors = stops.map(hexToRgb);
  if (colors.length === 0) return () => [0, 0, 0];
  return (t) => {
    const at = Math.min(1, Math.max(0, Number.isFinite(t) ? t : 0)) * (colors.length - 1);
    const low = Math.floor(at);
    const high = Math.min(colors.length - 1, low + 1);
    const a = colors[low]!;
    const b = colors[high]!;
    const f = at - low;
    return [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
  };
}

/** Colour of a value on a ramp over `domain`; values outside take the end colours. */
export function valueColor(
  rampOf: (t: number) => RGB,
  domain: [number, number],
): (value: number) => RGB {
  const [low, high] = domain;
  const span = high - low;
  return (value) => rampOf(span > 0 ? (value - low) / span : 0.5);
}

/** Colour of a category: the slot of its number, wrapping around. */
export function slotColor(slots: string[]): (id: number) => RGB {
  const colors = slots.map(hexToRgb);
  return (id) => colors[((Math.round(id) % colors.length) + colors.length) % colors.length]!;
}
