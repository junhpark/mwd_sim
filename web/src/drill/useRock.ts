// The rock of a session or of a saved record, asked for only while rock view is on.

import { useEffect, useMemo } from "react";

import type { Params, Schemas } from "../api/client";
import { forgetCached, useBytes, useResource } from "../api/resource";
import { hexToRgb, slotColor } from "../scene/colors";
import { fieldArray, gridOf } from "../scene/grid";
import { useMeta } from "../state/meta";
import type { RGB, RockGrid } from "./rock";

export interface Rock {
  grid: RockGrid | null;
  unitNames: string[] | null;
  hasVoids: boolean;
  colors: { unit: (id: number) => RGB; open: RGB };
}

/** `path` is the address of the rock (".../geology"); nothing is asked for while `on` is false,
 * and what was held is dropped when it goes off. */
export function useRock(path: string, on: boolean, params?: Params): Rock {
  const palette = useMeta((state) => state.meta?.tracks.colors);
  const geology = useResource<Schemas["Geology"]>(on ? path : null, params);
  const fields = geology.data?.fields ?? [];
  const unitField = fields.find((field) => field.name === "unit_id");
  const hasVoids = fields.some((field) => field.name === "is_void" && (field.max ?? 0) > 0);
  const unitBytes = useBytes(on && unitField ? `${path}/unit_id.bin` : null, params);
  const voidBytes = useBytes(on && hasVoids ? `${path}/is_void.bin` : null, params);
  const grid = useMemo<RockGrid | null>(() => {
    const made = gridOf(geology.data);
    if (!made || !unitField || !unitBytes.data || (hasVoids && !voidBytes.data)) return null;
    return {
      grid: made,
      units: fieldArray(unitBytes.data, unitField.dtype),
      voids: voidBytes.data ? fieldArray(voidBytes.data, "uint8") : null,
    };
  }, [geology.data, unitField, unitBytes.data, hasVoids, voidBytes.data]);
  useEffect(() => {
    if (!on) forgetCached(path);
  }, [on, path]);
  const colors = useMemo(
    () => ({ unit: slotColor(palette?.categorical ?? ["#888888"]), open: hexToRgb(palette?.void ?? "#888888") }),
    [palette],
  );
  return { grid, unitNames: on ? (geology.data?.unit_names ?? null) : null, hasVoids, colors };
}
