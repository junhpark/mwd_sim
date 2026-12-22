// The quality flags of a row: which bits are set, by the table of the server.

export interface QualityBit {
  bit: number;
  name: string;
  meaning: string;
}

/** The bits of `value` that the table knows, in the order of the table. */
export function decodeQuality(value: number | null | undefined, bits: QualityBit[]): QualityBit[] {
  if (value == null || !Number.isFinite(value) || value <= 0) return [];
  const flags = Math.trunc(value);
  // Bit values go beyond 2^31 nowhere in the contract, but stay safe with division.
  return bits.filter((item) => Math.floor(flags / item.bit) % 2 === 1);
}

/** The bit values that occur anywhere in a column of quality flags. */
export function bitsPresent(values: Float64Array, bits: QualityBit[]): QualityBit[] {
  const seen = new Set<number>();
  for (let i = 0; i < values.length; i++) {
    const value = values[i]!;
    if (!(value > 0)) continue;
    for (const item of bits) {
      if (!seen.has(item.bit) && Math.floor(value / item.bit) % 2 === 1) seen.add(item.bit);
    }
  }
  return bits.filter((item) => seen.has(item.bit));
}

export function hasBit(value: number, bit: number): boolean {
  return value > 0 && Math.floor(value / bit) % 2 === 1;
}
