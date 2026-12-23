// What the picture shows between two messages of the server (docs/PHASE5.md, design
// 4): the depth is joined by a straight line, so that the bit does not jump at high
// speeds. Pure. The picture is one message behind; it does not run ahead.

export interface Reading {
  hole: string;
  md_m: number | null; // reading of the depth sensor
  t_s: number; // time of the hole
  state: string;
  rods: number | null;
}

interface Stamped extends Reading {
  wall_ms: number; // when the message came
}

export interface Motion {
  from: Stamped | null;
  to: Stamped | null;
  /** Time of the hole at which the state of `to` began, as far as this screen saw it. */
  since_s: number | null;
}

export interface Shown {
  md_m: number | null;
  t_s: number;
  state: string;
  rods: number | null;
  stateAge_s: number | null;
  moving: boolean; // the picture has not yet arrived at the last message
}

export const START: Motion = { from: null, to: null, since_s: null };

// Messages come every 0.1 s; the join is kept between these bounds when they do not.
const SHORTEST_MS = 50;
const LONGEST_MS = 400;

/** A new message of the server. */
export function arrive(motion: Motion, reading: Reading, wall_ms: number): Motion {
  const last = motion.to;
  const next: Stamped = { ...reading, wall_ms };
  if (!last || last.hole !== reading.hole || reading.t_s < last.t_s) {
    return { from: null, to: next, since_s: null }; // another hole, or a screen that came back
  }
  if (last.t_s === reading.t_s && last.state === reading.state && last.md_m === reading.md_m && last.rods === reading.rods) {
    return motion; // nothing has moved (a pause)
  }
  // The state is seen to change with this message; within its stretch of time the
  // moment is not known, so the stretch's start is taken.
  const since_s = last.state === reading.state ? motion.since_s : last.t_s;
  return { from: last, to: next, since_s };
}

/** What to draw at a moment. */
export function shownAt(motion: Motion, wall_ms: number): Shown | null {
  const { from, to } = motion;
  if (!to) return null;
  let share = 1;
  if (from) {
    const stretch = Math.min(LONGEST_MS, Math.max(SHORTEST_MS, to.wall_ms - from.wall_ms));
    share = Math.min(1, Math.max(0, (wall_ms - to.wall_ms) / stretch));
  }
  const join = (a: number, b: number) => a + (b - a) * share;
  const t_s = from ? join(from.t_s, to.t_s) : to.t_s;
  const md_m = from && from.md_m !== null && to.md_m !== null ? join(from.md_m, to.md_m) : to.md_m;
  return {
    md_m,
    t_s,
    state: to.state,
    rods: to.rods,
    stateAge_s: motion.since_s === null ? null : Math.max(0, t_s - motion.since_s),
    moving: share < 1,
  };
}
