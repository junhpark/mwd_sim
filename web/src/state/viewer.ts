// The switches of the viewer. They stay as they are when another run is opened.

import { create } from "zustand";

import type { Axis } from "../tracks/model";

interface ViewerState {
  axis: Axis;
  truth: boolean;
  prediction: boolean;
  speed: number;
  scene: boolean; // the 3D view is shown
  pathChannel: string; // channel that colours the hole paths
  set: (patch: Partial<Omit<ViewerState, "set">>) => void;
}

export const SPEEDS = [1, 10, 60, 300];

export const useViewer = create<ViewerState>((set) => ({
  axis: "depth",
  truth: true,
  prediction: false,
  speed: 60,
  scene: true,
  pathChannel: "rop_m_s",
  set: (patch) => set(patch),
}));
