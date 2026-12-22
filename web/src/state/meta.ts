// What /api/meta says, read once: the channel dictionary with display units, quality
// bits, operating states, tracks and colours.

import { create } from "zustand";

import { api, type Channel, type Meta } from "../api/client";
import { reportError } from "./errors";

interface MetaState {
  meta: Meta | null;
  channels: Map<string, Channel>;
  load: () => Promise<void>;
}

export const useMeta = create<MetaState>((set, get) => ({
  meta: null,
  channels: new Map(),
  load: async () => {
    if (get().meta) return;
    try {
      const meta = await api.meta();
      set({ meta, channels: new Map(meta.channels.map((c) => [c.name, c])) });
    } catch (error) {
      reportError(error);
    }
  },
}));
