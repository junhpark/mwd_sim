// Errors shown in the bar below the top band.

import { create } from "zustand";

import { ApiError } from "../api/client";
import { S } from "../strings";

export interface ShownError {
  id: number;
  message: string;
  details: string[];
}

interface ErrorState {
  items: ShownError[];
  report: (error: unknown) => void;
  dismiss: (id: number) => void;
}

let nextId = 1;

export function describe(error: unknown): { message: string; details: string[] } {
  if (error instanceof ApiError) {
    if (error.code === "network") return { message: S.errors.network, details: [] };
    return {
      message: error.message,
      details: error.errors.map((item) => (item.loc ? `${item.loc}: ${item.msg}` : item.msg)),
    };
  }
  if (error instanceof Error) return { message: error.message, details: [] };
  return { message: String(error), details: [] };
}

export const useErrors = create<ErrorState>((set) => ({
  items: [],
  report: (error) => {
    if (error instanceof DOMException && error.name === "AbortError") return;
    console.error(error);
    const shown = { id: nextId++, ...describe(error) };
    // The same message is not stacked.
    set((state) => ({
      items: [...state.items.filter((item) => item.message !== shown.message), shown].slice(-4),
    }));
  },
  dismiss: (id) => set((state) => ({ items: state.items.filter((item) => item.id !== id) })),
}));

export function reportError(error: unknown): void {
  useErrors.getState().report(error);
}
