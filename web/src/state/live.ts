// The websocket of a manual control session and what the screen keeps of its messages.

import { create } from "zustand";

import { apply, type ClientMessage, EMPTY, type LiveData, type ServerMessage } from "../manual/live";

// Close codes of the server (api/routes_sessions.py).
const CLOSE_FINISHED = 4000;
const CLOSE_NOT_FOUND = 4404;
const CLOSE_TAKEN_OVER = 4409;

export type Link = "connecting" | "open" | "lost" | "gone" | "taken" | "finished";

interface LiveState {
  sessionId: string | null;
  link: Link;
  data: LiveData;
  connect: (sessionId: string) => void;
  send: (message: ClientMessage) => void;
  leave: () => void;
}

let socket: WebSocket | null = null;

export function socketUrl(sessionId: string): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/sessions/${encodeURIComponent(sessionId)}/ws`;
}

export const useLive = create<LiveState>((set, get) => ({
  sessionId: null,
  link: "connecting",
  data: EMPTY,

  connect: (sessionId) => {
    get().leave();
    const mine = new WebSocket(socketUrl(sessionId));
    socket = mine;
    set({ sessionId, link: "connecting", data: EMPTY });
    mine.onopen = () => {
      if (socket === mine) set({ link: "open" });
    };
    mine.onmessage = (event) => {
      if (socket !== mine) return;
      const message = JSON.parse(event.data as string) as ServerMessage;
      set((state) => ({ data: apply(state.data, message) }));
    };
    mine.onclose = (event) => {
      if (socket !== mine) return;
      socket = null;
      const link: Link =
        event.code === CLOSE_FINISHED
          ? "finished"
          : event.code === CLOSE_NOT_FOUND
            ? "gone"
            : event.code === CLOSE_TAKEN_OVER
              ? "taken"
              : "lost";
      set({ link });
    };
  },

  send: (message) => {
    if (socket?.readyState !== WebSocket.OPEN) return;
    // An answer to this message replaces the last error.
    set((state) => (state.data.error ? { data: { ...state.data, error: null } } : state));
    socket.send(JSON.stringify(message));
  },

  leave: () => {
    const open = socket;
    socket = null;
    open?.close();
    set({ sessionId: null, link: "connecting", data: EMPTY });
  },
}));
