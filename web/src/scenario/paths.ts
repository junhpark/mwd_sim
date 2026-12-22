// A scenario is a tree of mappings, lists and scalars. The form reads and writes it
// by dotted paths ("equipment.0.control.rpm"), the same paths that the server uses
// to say where a problem is. Pure functions; a write gives a new tree.

export type Json = null | boolean | number | string | Json[] | { [key: string]: Json };
export type Tree = { [key: string]: Json };
export interface Problem {
  loc: string;
  msg: string;
}

const isIndex = (key: string) => /^\d+$/.test(key);
const split = (path: string) => (path === "" ? [] : path.split("."));

/** The value at a path, or undefined if the path leaves the tree. */
export function getAt(tree: Json | undefined, path: string): Json | undefined {
  let at: Json | undefined = tree;
  for (const key of split(path)) {
    if (at === null || typeof at !== "object") return undefined;
    at = Array.isArray(at) ? at[Number(key)] : at[key];
  }
  return at;
}

/**
 * A tree with `value` at the path. Mappings and lists on the way are made; undefined
 * removes the key (the default of the scenario then applies).
 */
export function setAt<T extends Json>(tree: T, path: string, value: Json | undefined): T {
  const keys = split(path);
  const write = (node: Json | undefined, depth: number): Json | undefined => {
    if (depth === keys.length) return value;
    const key = keys[depth]!;
    if (Array.isArray(node) || (node == null && isIndex(key))) {
      const list = [...((node as Json[] | undefined) ?? [])];
      const next = write(list[Number(key)], depth + 1);
      if (next === undefined) list.splice(Number(key), 1);
      else list[Number(key)] = next;
      return list;
    }
    const map = { ...(node !== null && typeof node === "object" ? (node as Tree) : {}) };
    const next = write(map[key], depth + 1);
    if (next === undefined) delete map[key];
    else map[key] = next;
    return map;
  };
  return write(tree, 0) as T;
}

/** A tree with the list at the path changed by `change`. */
export function editList<T extends Json>(tree: T, path: string, change: (list: Json[]) => Json[]): T {
  const found = getAt(tree, path);
  return setAt(tree, path, change(Array.isArray(found) ? [...found] : []));
}

/** Move item `index` of a list by `step` places (kept inside the list). */
export function moved(list: Json[], index: number, step: number): Json[] {
  const to = index + step;
  if (to < 0 || to >= list.length) return list;
  const out = [...list];
  const [item] = out.splice(index, 1);
  out.splice(to, 0, item!);
  return out;
}

/** A mapping with one key renamed in place: the order of the keys is kept. */
export function renameKey(map: Tree, from: string, to: string): Tree {
  if (from === to || !(from in map) || to in map || to === "") return map;
  return Object.fromEntries(Object.entries(map).map(([key, value]) => [key === from ? to : key, value]));
}

/** A name that is not yet a key of the mapping: base_1, base_2, ... */
export function freshKey(map: Tree | undefined, base: string): string {
  for (let n = 1; ; n++) {
    const name = `${base}_${n}`;
    if (!map || !(name in map)) return name;
  }
}

// Pydantic names the chosen member of a tagged union in the path of a problem
// ("pattern.bench_grid.rows"). The scenario itself has no such level.
const TAGGED: [RegExp, string][] = [
  [/^pattern\.(bench_grid|face_parallel|fan|hole_list)(\.|$)/, "pattern$2"],
  [/^(geology\.features\.\d+)\.(fracture_zone|void|joint|thin_layer)(\.|$)/, "$1$3"],
  [/^(effects\.injections\.\d+)\.[a-z_]+(\.|$)/, "$1$2"],
];

/** The path of a problem as a path of the scenario tree. */
export function treePath(loc: string): string {
  let path = loc;
  for (const [pattern, replacement] of TAGGED) path = path.replace(pattern, replacement);
  return path.replace(/\.$/, "");
}

/** Problems at a path or below it (a vector input shows those of its numbers). */
export function problemsAt(problems: Problem[], path: string): Problem[] {
  return problems.filter((problem) => {
    const at = treePath(problem.loc);
    return at === path || at.startsWith(`${path}.`);
  });
}

/** Problems that no input of the form shows: the form lists them on their own. */
export function problemsElsewhere(problems: Problem[], shown: Iterable<string>): Problem[] {
  const paths = [...shown];
  return problems.filter((problem) => {
    const at = treePath(problem.loc);
    return !paths.some((path) => at === path || at.startsWith(`${path}.`));
  });
}

/** What a number input holds as a value of the tree: "" removes the key. */
export function parseNumber(text: string): number | undefined | null {
  const trimmed = text.trim();
  if (trimmed === "") return undefined;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null; // null: not a number, keep the old value
}

/** A list of numbers from text such as "0, 15, 30"; null if a part is not a number. */
export function parseNumbers(text: string): number[] | null {
  const parts = text.split(/[\s,]+/).filter((part) => part !== "");
  const values = parts.map(Number);
  return values.every(Number.isFinite) ? values : null;
}
