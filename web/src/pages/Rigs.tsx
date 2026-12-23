// The rig models alone, one for each kind of site (docs/PHASE5.md, work item 4).
// A view for looking at the models and their poses; the address takes the hole, the
// depth and the state: /rigs?hole=1&md=2.5&state=DRILL&rods=2&age=30.

import { OrbitControls } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { useLayoutEffect, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import { fitView, rigPoints } from "../rig/camera";
import { type Pose, poseOf } from "../rig/pose";
import { RigModel } from "../rig/RigModel";
import { type Sample, SAMPLES } from "../rig/samples";
import { toScene } from "../scene/grid";
import { S } from "../strings";

const FOV_DEG = 32;
const KINDS = ["bench", "drift", "fan"] as const;
// From where each rig is looked at (target to camera, ENU).
const FROM: Record<(typeof KINDS)[number], [number, number, number]> = {
  bench: [-0.45, -1, 0.35],
  drift: [0.55, -1, 0.4],
  fan: [-1, -0.75, 0.35],
};

function Camera({ pose, sample, from }: { pose: Pose; sample: Sample; from: [number, number, number] }) {
  const camera = useThree((state) => state.camera);
  const size = useThree((state) => state.size);
  const controls = useThree((state) => state.controls) as { target: { set: (...at: number[]) => void }; update: () => void } | null;
  const invalidate = useThree((state) => state.invalidate);
  const view = useMemo(
    () => fitView(rigPoints(pose, sample.rig), from, FOV_DEG, size.width / Math.max(size.height, 1)),
    [pose, sample, from, size.width, size.height],
  );
  useLayoutEffect(() => {
    camera.position.set(...toScene(view.position));
    camera.near = 0.1;
    camera.far = 500;
    camera.updateProjectionMatrix();
    if (controls) {
      controls.target.set(...toScene(view.target));
      controls.update();
    } else {
      camera.lookAt(...toScene(view.target));
    }
    invalidate();
  }, [camera, controls, view, invalidate]);
  return null;
}

export function Lights() {
  return (
    <>
      <ambientLight intensity={1.5} />
      <directionalLight position={[6, 12, 8]} intensity={2.2} />
      <directionalLight position={[-8, 5, -6]} intensity={0.7} />
    </>
  );
}

export function Rigs() {
  const [params] = useSearchParams();
  const state = params.get("state") ?? "DRILL";
  const number = (name: string): number | null => {
    const text = params.get(name);
    return text === null || text === "" || Number.isNaN(Number(text)) ? null : Number(text);
  };
  const md = number("md");
  return (
    <div className="console console-page rigs-page" data-testid="rigs">
      <header className="console-head">
        <h1 className="console-title">{S.rigs.title}</h1>
        <span className="console-hole">{S.rigs.note}</span>
      </header>
      <div className="rigs">
        {KINDS.map((kind) => {
          const sample = SAMPLES[kind];
          const index = Math.min(number("hole") ?? 0, sample.site.holes.length - 1);
          const pose = poseOf({
            site: sample.site,
            rig: sample.rig,
            hole: sample.site.holes[index]!,
            md_m: md ?? 1,
            state,
            rods: number("rods"),
            stateAge_s: number("age"),
          });
          return (
            <figure
              key={kind}
              className="rig-figure"
              data-testid={`rig-${kind}`}
              data-kind={sample.rig.kind}
              data-state={pose.state}
              data-rods={pose.rods}
              data-head-travel={pose.head.travel_m.toFixed(3)}
              data-bit={pose.bit_s_m.toFixed(3)}
              data-warning={pose.warning}
            >
              <Canvas flat frameloop="demand" dpr={[1, 2]} camera={{ fov: FOV_DEG }} gl={{ antialias: true, preserveDrawingBuffer: true }}>
                <OrbitControls makeDefault enableDamping={false} />
                <Camera pose={pose} sample={sample} from={FROM[kind]} />
                <Lights />
                <RigModel pose={pose} rig={sample.rig} />
              </Canvas>
              <figcaption>
                {S.sites.rigs[sample.rig.kind] ?? sample.rig.kind} · {S.sites.methods[sample.rig.method] ?? sample.rig.method} ·{" "}
                {S.rigs.hole} {sample.site.holes[index]!.hole_id} · {S.rigs.depth} {pose.bit_s_m.toFixed(2)} m ·{" "}
                {S.drill.states[pose.state] ?? pose.state}
              </figcaption>
            </figure>
          );
        })}
      </div>
    </div>
  );
}
