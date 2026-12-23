// What the UI remembers while it is open: the run that the viewer showed last, the
// drilling session in progress and the last record. The last two outlive a reload of
// the page (sessionStorage); nothing is kept after the tab is closed.

import { create } from "zustand";

const KEY = "mwd-sim.session";

/** How a drilling session was started from the site screen. */
export interface DrillOptions {
  drive: "auto" | "manual";
  /** The choice of the site screen and its rock view, to start the same again. */
  from?: string;
  truth?: boolean;
}

interface Kept {
  drillSessionId: string | null;
  reviewRunId: string | null;
  drillOptions: Record<string, DrillOptions>;
}

interface SessionState extends Kept {
  lastRunId: string | null; // the run that the viewer showed last
  setLastRun: (runId: string | null) => void;
  /** A drilling session is in progress (null: none). */
  setDrill: (sessionId: string | null, options?: DrillOptions) => void;
  /** The record that the result screen shows from the top band. */
  setReview: (runId: string | null) => void;
}

const EMPTY: Kept = { drillSessionId: null, reviewRunId: null, drillOptions: {} };

function read(): Kept {
  try {
    const text = window.sessionStorage.getItem(KEY);
    return text ? { ...EMPTY, ...(JSON.parse(text) as Partial<Kept>) } : EMPTY;
  } catch {
    return EMPTY; // no storage (private mode) or not JSON: start empty
  }
}

function write(kept: Kept): void {
  try {
    window.sessionStorage.setItem(KEY, JSON.stringify(kept));
  } catch {
    // Without storage the top band forgets the session on a reload; nothing else.
  }
}

export const useSession = create<SessionState>((set, get) => {
  const keep = (changes: Partial<Kept>) => {
    set(changes);
    const { drillSessionId, reviewRunId, drillOptions } = get();
    write({ drillSessionId, reviewRunId, drillOptions });
  };
  return {
    ...read(),
    lastRunId: null,
    setLastRun: (lastRunId) => set({ lastRunId }),
    setDrill: (drillSessionId, options) => {
      // Options of sessions that are over are dropped with them.
      const drillOptions =
        drillSessionId && options
          ? { [drillSessionId]: options }
          : drillSessionId
            ? { [drillSessionId]: get().drillOptions[drillSessionId] ?? { drive: "auto" } }
            : {};
      keep({ drillSessionId, drillOptions });
    },
    setReview: (reviewRunId) => keep({ reviewRunId }),
  };
});
