// Pictures of the three kinds of site for the cards (docs/PHASE5.md, design 2): a
// bench in section, a face seen from the drift, a fan in section. Drawn here; no
// image files.

import { S } from "../strings";

const ROCK = "var(--picto-rock)";
const LINE = "var(--picto-line)";
const HOLE = "var(--picto-hole)";

function Bench() {
  return (
    <>
      {/* The bench in section: the top, the free face, the floor in front of it. */}
      <path d="M4 28 H78 V66 H116 V76 H4 Z" fill={ROCK} />
      <path d="M4 28 H78 V66 H116" fill="none" stroke={LINE} strokeWidth="1.5" />
      {[24, 42, 60].map((x) => (
        <line key={x} x1={x} y1={28} x2={x} y2={68} stroke={HOLE} strokeWidth="3" strokeLinecap="round" />
      ))}
      {/* The mast of a rig over the first hole. */}
      <path d="M22 28 V8 H26 V28 M14 28 H34" fill="none" stroke={LINE} strokeWidth="1.5" />
    </>
  );
}

function Drift() {
  return (
    <>
      <rect x="4" y="4" width="112" height="72" fill={ROCK} />
      {/* The face: flat floor, arched roof. */}
      <path d="M30 70 V34 Q60 6 90 34 V70 Z" fill="var(--picto-open)" stroke={LINE} strokeWidth="1.5" />
      {[44, 60, 76].flatMap((x) =>
        [40, 56].map((y) => <circle key={`${x}-${y}`} cx={x} cy={y} r="3" fill={HOLE} />),
      )}
    </>
  );
}

function Fan() {
  const pivot = { x: 60, y: 56 };
  const ends = [
    [22, 30],
    [38, 12],
    [60, 6],
    [82, 12],
    [98, 30],
  ];
  return (
    <>
      <rect x="4" y="4" width="112" height="72" fill={ROCK} />
      <path d="M44 76 V56 H76 V76 Z" fill="var(--picto-open)" stroke={LINE} strokeWidth="1.5" />
      {ends.map(([x, y]) => (
        <line
          key={`${x}-${y}`}
          x1={pivot.x}
          y1={pivot.y}
          x2={x}
          y2={y}
          stroke={HOLE}
          strokeWidth="3"
          strokeLinecap="round"
        />
      ))}
    </>
  );
}

export function Pictogram({ kind }: { kind: string }) {
  return (
    <svg
      className="pictogram"
      viewBox="0 0 120 80"
      role="img"
      aria-label={S.sites.pictures[kind] ?? kind}
      data-kind={kind}
    >
      {kind === "bench" ? <Bench /> : kind === "fan" ? <Fan /> : <Drift />}
    </svg>
  );
}
