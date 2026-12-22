// The scenario being edited. The form writes the tree, the YAML tab writes the text;
// after either, the server checks the scenario and gives the other form back, so
// both always show the same scenario.

import { create } from "zustand";

import { api, type Schemas } from "../api/client";
import type { Problem, Tree } from "../scenario/paths";
import { reportError } from "./errors";

type Validation = Schemas["Validation"];

interface ScenarioState {
  presets: Schemas["PresetInfo"][];
  catalog: Schemas["EquipmentCatalog"] | null;
  preset: string | null; // the preset that was opened
  yaml: string;
  raw: Tree | null; // the scenario as written (no defaults); null: the text is not YAML
  filled: Tree | null; // with defaults, of the last valid check
  limits: Schemas["ConfigLimits"][]; // of the last valid check
  holes: number | null;
  problems: Problem[];
  ok: boolean;
  pending: boolean; // a check is waiting or on its way
  loadLists: () => Promise<void>;
  open: (name: string) => Promise<void>;
  edit: (change: (raw: Tree) => Tree) => void;
  setYaml: (text: string) => void;
}

const WAIT_MS = 350;
let timer: ReturnType<typeof setTimeout> | undefined;
let sequence = 0;

export const useScenario = create<ScenarioState>((set, get) => {
  const apply = (answer: Validation, from: "tree" | "yaml" | "open") => {
    const valid = answer.ok && answer.scenario;
    set({
      // The form keeps its own tree and takes the text; the text editor the reverse.
      ...(from === "tree" ? {} : { raw: (answer.raw as Tree | null) ?? null }),
      ...(from === "yaml" ? {} : { yaml: answer.yaml ?? get().yaml }),
      problems: answer.errors,
      ok: answer.ok,
      pending: false,
      ...(valid
        ? { filled: answer.scenario as Tree, limits: answer.limits, holes: answer.holes ?? null }
        : {}),
    });
  };

  const check = (from: "tree" | "yaml", wait = WAIT_MS) => {
    clearTimeout(timer);
    const mine = ++sequence;
    set({ pending: true });
    timer = setTimeout(async () => {
      const state = get();
      try {
        const answer = await api.validate(
          from === "tree" ? { scenario: state.raw } : { yaml: state.yaml },
        );
        if (mine === sequence) apply(answer, from);
      } catch (error) {
        if (mine !== sequence) return;
        set({ pending: false, ok: false });
        reportError(error);
      }
    }, wait);
  };

  return {
    presets: [],
    catalog: null,
    preset: null,
    yaml: "",
    raw: null,
    filled: null,
    limits: [],
    holes: null,
    problems: [],
    ok: false,
    pending: false,

    loadLists: async () => {
      try {
        const [presets, catalog] = await Promise.all([api.presets(), api.equipment()]);
        set({ presets: presets.presets, catalog });
      } catch (error) {
        reportError(error);
      }
    },

    open: async (name) => {
      clearTimeout(timer);
      const mine = ++sequence;
      set({ pending: true });
      try {
        const preset = await api.preset(name);
        const answer = await api.validate({ yaml: preset.yaml });
        if (mine !== sequence) return;
        set({ preset: name, filled: null, limits: [], holes: null });
        apply(answer, "open");
      } catch (error) {
        if (mine === sequence) set({ pending: false });
        reportError(error);
      }
    },

    edit: (change) => {
      const raw = get().raw;
      if (!raw) return;
      set({ raw: change(raw) });
      check("tree");
    },

    setYaml: (text) => {
      set({ yaml: text });
      check("yaml");
    },
  };
});
