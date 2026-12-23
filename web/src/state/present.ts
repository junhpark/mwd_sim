// Presentation mode and the help of the keys (docs/PHASE5.md, design 8): kept for the
// app frame, which hides its top band while a screen presents.

import { create } from "zustand";

interface PresentState {
  presenting: boolean;
  help: boolean;
  setPresenting: (on: boolean) => void;
  setHelp: (on: boolean) => void;
}

export const usePresent = create<PresentState>((set) => ({
  presenting: false,
  help: false,
  setPresenting: (presenting) => set({ presenting }),
  setHelp: (help) => set({ help }),
}));
