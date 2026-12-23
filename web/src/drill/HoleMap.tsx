// The holes of the site as a small plan (docs/PHASE5.md, design 3): which are done,
// which one is being drilled, which are to come. A bench is seen from above; a face
// and a fan are seen along the drift.

import type { Schemas } from "../api/client";
import { groundOf, type Vec3 } from "../rig/pose";
import { S } from "../strings";

type Site = Schemas["Site"];

const W = 200;
const H = 150;
const PAD = 22;

export function HoleMap({ site, current, ends }: { site: Site; current: string; ends: Record<string, number> }) {
  const ground = groundOf(site);
  // Two axes of the picture: to the right and up, in ENU.
  const [right, up]: [Vec3, Vec3] =
    site.kind === "bench" ? [ground.forward, ground.left] : [[-ground.left[0], -ground.left[1], -ground.left[2]], [0, 0, 1]];
  const flat = (point: number[]): [number, number] => [
    point[0]! * right[0] + point[1]! * right[1] + point[2]! * right[2],
    point[0]! * up[0] + point[1]! * up[1] + point[2]! * up[2],
  ];
  const holes = site.holes.map((hole) => {
    const toe = hole.collar_m.map((value, k) => value + hole.direction[k]! * hole.length_m);
    return { hole, from: flat(hole.collar_m), to: flat(toe) };
  });
  const xs = holes.flatMap((item) => [item.from[0], item.to[0]]);
  const ys = holes.flatMap((item) => [item.from[1], item.to[1]]);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const scale = Math.min((W - 2 * PAD) / Math.max(x1 - x0, 1e-6), (H - 2 * PAD) / Math.max(y1 - y0, 1e-6), 40);
  const at = ([x, y]: [number, number]): [number, number] => [
    W / 2 + (x - (x0 + x1) / 2) * scale,
    H / 2 - (y - (y0 + y1) / 2) * scale,
  ];
  return (
    <section className="hole-map" aria-label={S.drill.holes} data-testid="hole-map">
      <h2>{S.drill.holes}</h2>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={S.drill.holes}>
        {holes.map(({ hole, from, to }) => {
          const [ax, ay] = at(from);
          const [bx, by] = at(to);
          const state = hole.hole_id === current ? "current" : ends[hole.hole_id] !== undefined ? "done" : "planned";
          const long = Math.hypot(bx - ax, by - ay) > 4; // a hole seen from its side
          return (
            <g key={hole.hole_id} className={`map-hole map-${state}`} data-testid={`map-${hole.hole_id}`} data-state={state}>
              {long && <line x1={ax} y1={ay} x2={bx} y2={by} />}
              <circle cx={ax} cy={ay} r={state === "current" ? 5 : 4} />
              {!long && (
                <text x={ax} y={ay - 9} textAnchor="middle">
                  {hole.hole_id.replace(/^H0*/, "")}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <p className="map-legend">
        <span className="map-key map-done" /> {S.drill.mapDone}
        <span className="map-key map-current" /> {S.drill.mapCurrent}
        <span className="map-key map-planned" /> {S.drill.mapPlanned}
      </p>
    </section>
  );
}
