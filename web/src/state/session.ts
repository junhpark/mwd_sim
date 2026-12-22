// What the UI remembers while it is open.

import { create } from "zustand";

interface SessionState {
  lastRunId: string | null; // the run that the viewer showed last
  setLastRun: (runId: string | null) => void;
}

export const useSession = create<SessionState>((set) => ({
  lastRunId: null,
  setLastRun: (lastRunId) => set({ lastRunId }),
}));
