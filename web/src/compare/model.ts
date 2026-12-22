// The variants of a strategy comparison as the screen edits them. Pure.

export interface ChangeDraft {
  path: string; // dotted path into the scenario: equipment.0.control.mode
  value: string; // as typed
}

export interface VariantDraft {
  name: string;
  changes: ChangeDraft[];
}

export interface Variant {
  name: string;
  changes: Record<string, unknown>;
}

export const MAX_VARIANTS = 4;
const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$/;
// What a variant must leave alone (the server refuses these too).
const FIXED = ["geology", "pattern", "seed", "seeds", "schema_version"];

/** The value that a text stands for: a number, true or false, a JSON list or mapping, or the text. */
export function parseValue(text: string): unknown {
  const trimmed = text.trim();
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  if (trimmed !== "" && Number.isFinite(Number(trimmed))) return Number(trimmed);
  if (trimmed.startsWith("[") || trimmed.startsWith("{")) {
    try {
      return JSON.parse(trimmed);
    } catch {
      return trimmed;
    }
  }
  return trimmed;
}

export function showValue(value: unknown): string {
  return typeof value === "object" && value !== null ? JSON.stringify(value) : String(value);
}

export function draftsOf(variants: Variant[]): VariantDraft[] {
  return variants.map((variant) => ({
    name: variant.name,
    changes: Object.entries(variant.changes).map(([path, value]) => ({ path, value: showValue(value) })),
  }));
}

export type DraftProblem = "name" | "base" | "repeated" | "empty" | "path" | "fixed" | "value";

/** What is wrong with a draft (the first problem), or null. */
export function draftProblem(draft: VariantDraft, others: string[]): DraftProblem | null {
  const name = draft.name.trim();
  if (!NAME.test(name)) return "name";
  if (name === "base") return "base";
  if (others.includes(name)) return "repeated";
  if (draft.changes.length === 0) return "empty";
  const paths = new Set<string>();
  for (const change of draft.changes) {
    const path = change.path.trim();
    if (path === "" || path.startsWith(".") || path.endsWith(".") || paths.has(path)) return "path";
    if (FIXED.includes(path.split(".")[0]!)) return "fixed";
    if (change.value.trim() === "") return "value";
    paths.add(path);
  }
  return null;
}

export function problemsOf(drafts: VariantDraft[]): (DraftProblem | null)[] {
  return drafts.map((draft, i) =>
    draftProblem(
      draft,
      drafts.filter((_, j) => j < i).map((other) => other.name.trim()),
    ),
  );
}

export function variantsOf(drafts: VariantDraft[]): Variant[] {
  return drafts.map((draft) => ({
    name: draft.name.trim(),
    changes: Object.fromEntries(draft.changes.map((c) => [c.path.trim(), parseValue(c.value)])),
  }));
}

/** A name for the next variant that is not taken. */
export function freshName(taken: string[]): string {
  for (let n = taken.length + 1; ; n++) {
    const name = `variant_${n}`;
    if (!taken.includes(name)) return name;
  }
}

/** `equipment.0.control.mode: const_rop` as `control.mode = const_rop`. */
export function changeText(path: string, value: unknown): string {
  return `${path.split(".").slice(-2).join(".")} = ${showValue(value)}`;
}

/** Length of each bar as a share of the longest; a blank has no bar. */
export function barShares(values: (number | null | undefined)[]): number[] {
  const most = Math.max(0, ...values.map((value) => (value == null ? 0 : Math.abs(value))));
  return values.map((value) => (value == null || most === 0 ? 0 : Math.abs(value) / most));
}
