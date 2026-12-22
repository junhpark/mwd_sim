// The switches of the viewer. They stay as they are when another run is opened.

import { create } from "zustand";

import type { Axis } from "../tracks/model";

interface ViewerState {
  axis: Axis;
  truth: boolean;
  prediction: boolean;
  speed: number;
  set: (patch: Partial<Omit<ViewerState, "set">>) => void;
}

export const SPEEDS = [1, 10, 60, 300];

export const useViewer = create<ViewerState>((set) => ({
  axis: "depth",
  truth: true,
  prediction: false,
  speed: 60,
  set: (patch) => set(patch),
}));
