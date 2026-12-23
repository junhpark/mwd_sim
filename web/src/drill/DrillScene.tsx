// The 3D picture of the drill screen: the site cut along the hole, the holes, and
// the rig in the pose of the moment (docs/PHASE5.md, design 4). It draws what the
// pure modules work out (rig/pose.ts, rig/camera.ts, drill/shape.ts, drill/motion.ts)
// and puts the pose on the frame as data- attributes for the browser tests.

import { OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { type RefObject, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";

import type { Schemas } from "../api/client";
import { type CameraName, cameraShot, type Stage } from "../rig/camera";
import { type Pose, poseOf, type Vec3 } from "../rig/pose";
import { RigModel } from "../rig/RigModel";
import { TONES } from "../rig/tones";
import { toScene } from "../scene/grid";
import { arrive, type Motion, type Reading, type Shown, shownAt, START } from "./motion";
import { depthOf, type Drilled, paintPanel, panelSize, reveal, type RGB, type RockGrid, type RockView } from "./rock";
import { type Cut, cutOf, holeStrip, onCut, type Panel, sitePanels, type Surface } from "./shape";

type Site = Schemas["Site"];
type Rig = Schemas["Rig"];

/** The greys of the site: one for the rock that is cut, others for what is open. */
export const SITE_TONES: Record<Surface, string> = {
  cut: "#3a4048",
  ground: "#4b525c",
  glass: "#8a93a1",
  floor: "#434a54",
  wall: "#2b3037",
  face: "#353b43",
  end: "#16191e",
};
export const HOLE_TONE = "#08090b"; // the inside of a hole
export const BACKGROUND = "#12151a"; // --c-bg
const FRAME_MS = 33;
// A thin hole is drawn at least this wide, and its rods with it (a display value).
const LEAST_HOLE_M = 0.11;

export interface DrillSceneProps {
  site: Site;
  rig: Rig;
  /** Index of the hole in `site.holes`. */
  index: number;
  reading: Reading;
  /** Depth that the hole has reached (the logger's). */
  bottom_m: number;
  /** Depth of the holes that are over, by hole id; a hole without one was not started. */
  ends: Record<string, number>;
  running: boolean;
  camera: CameraName;
  follow: boolean;
  warningStates: readonly string[];
  /** Rock view: what is shown of the rock, and the rock once the server has sent it. */
  rockView: RockView;
  rock: RockGrid | null;
  rockColors: { unit: (id: number) => RGB; open: RGB };
}

const hexOf = (hex: string): RGB => [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16)) as RGB;
/** Shown of the rock in steps of this depth, m (the face is painted anew at every step). */
const REVEAL_STEP_M = 0.05;

/** A cut panel with the rock on it: all of it, or as far as the holes have gone. */
function RockQuad({
  corners,
  rock,
  colors,
  holes,
}: {
  corners: Vec3[];
  rock: RockGrid;
  colors: DrillSceneProps["rockColors"];
  holes: Drilled[] | null; // null: all of the rock
}) {
  const invalidate = useThree((state) => state.invalidate);
  const painted = useMemo(() => paintPanel(corners, panelSize(corners), rock, colors.unit, colors.open), [corners, rock, colors]);
  const texture = useMemo(() => {
    const made = new THREE.DataTexture(new Uint8Array(painted.full.length), painted.width, painted.height, THREE.RGBAFormat);
    made.colorSpace = THREE.SRGBColorSpace;
    made.magFilter = THREE.NearestFilter;
    made.minFilter = THREE.LinearFilter;
    return made;
  }, [painted]);
  useEffect(() => () => texture.dispose(), [texture]);
  // The depth of every pixel for every hole is worked out once; only the reach changes.
  const shape = holes?.map((hole) => `${hole.collar.join(",")}|${hole.direction.join(",")}|${hole.radial}`).join(";") ?? null;
  const depths = useMemo(
    () => (holes ? holes.map((hole) => depthOf(painted.points, hole)) : null),
    [painted, shape],
  );
  const reach = holes?.map((hole) => Math.floor(hole.depth_m / REVEAL_STEP_M) * REVEAL_STEP_M).join(",") ?? "";
  useEffect(() => {
    const shown = holes && depths ? holes.map((hole, k) => ({ depth: depths[k]!, reached_m: hole.depth_m })) : null;
    (texture.image.data as Uint8Array).set(reveal(painted, hexOf(SITE_TONES.cut), shown));
    texture.needsUpdate = true;
    invalidate();
  }, [painted, texture, depths, reach, invalidate]);

  const geometry = useMemo(() => {
    const made = new THREE.BufferGeometry();
    made.setAttribute("position", new THREE.Float32BufferAttribute(corners.map((corner) => toScene(corner)).flat(), 3));
    made.setAttribute("uv", new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2));
    made.setIndex([0, 1, 2, 0, 2, 3]);
    return made;
  }, [corners]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  return (
    <mesh geometry={geometry}>
      <meshBasicMaterial map={texture} side={THREE.DoubleSide} toneMapped={false} />
    </mesh>
  );
}

function Quad({ corners, color, opacity = 1, order = 0 }: { corners: Vec3[]; color: string; opacity?: number; order?: number }) {
  const geometry = useMemo(() => {
    const made = new THREE.BufferGeometry();
    const at = corners.map((corner) => toScene(corner));
    const flat: number[] = [];
    for (let k = 1; k + 1 < at.length; k++) flat.push(...at[0]!, ...at[k]!, ...at[k + 1]!);
    made.setAttribute("position", new THREE.Float32BufferAttribute(flat, 3));
    return made;
  }, [corners]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  return (
    <mesh geometry={geometry} renderOrder={order}>
      <meshBasicMaterial
        color={color}
        side={THREE.DoubleSide}
        transparent={opacity < 1}
        opacity={opacity}
        depthWrite={opacity >= 1}
        toneMapped={false}
        polygonOffset={order > 0}
        polygonOffsetFactor={-order}
        polygonOffsetUnits={-order}
      />
    </mesh>
  );
}

function SiteShape({
  panels,
  rock,
  colors,
  holes,
}: {
  panels: Panel[];
  rock: RockGrid | null; // null: the cut is one grey
  colors: DrillSceneProps["rockColors"];
  holes: Drilled[] | null;
}) {
  return (
    <>
      {panels.map((panel, k) =>
        rock && panel.surface === "cut" && panel.corners.length === 4 ? (
          <RockQuad key={k} corners={panel.corners} rock={rock} colors={colors} holes={holes} />
        ) : (
          <Quad key={k} corners={panel.corners} color={SITE_TONES[panel.surface]} opacity={panel.surface === "glass" ? 0.16 : 1} />
        ),
      )}
    </>
  );
}

/** A ring around the mouth of a hole. */
function Collar({ hole, radius, current }: { hole: Site["holes"][number]; radius: number; current: boolean }) {
  const turn = useMemo(
    () => new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 0, 1), new THREE.Vector3(...toScene(hole.direction)).normalize()),
    [hole.direction],
  );
  return (
    <mesh position={toScene(hole.collar_m)} quaternion={turn} renderOrder={3}>
      <ringGeometry args={[radius * 1.25, radius * 1.25 + 0.035, 28]} />
      <meshBasicMaterial color={current ? TONES.accent : TONES.light} side={THREE.DoubleSide} toneMapped={false} depthTest={false} transparent />
    </mesh>
  );
}

interface Applied {
  shot: string;
}

/** Places the camera; with "follow" it stays on the bit. */
function Camera({ name, stage, follow, bit }: { name: CameraName; stage: Stage; follow: boolean; bit: Vec3 }) {
  const camera = useThree((state) => state.camera) as THREE.PerspectiveCamera;
  const size = useThree((state) => state.size);
  const controls = useThree((state) => state.controls) as { target: THREE.Vector3; update: () => void } | null;
  const invalidate = useThree((state) => state.invalidate);
  const applied = useRef<Applied>({ shot: "" });
  const aspect = size.width / Math.max(size.height, 1);
  const shot = useMemo(() => cameraShot(name, stage, aspect, follow ? bit : null), [name, stage, aspect, follow, bit]);
  useLayoutEffect(() => {
    const key = JSON.stringify(shot);
    if (applied.current.shot === key || !controls) return;
    applied.current.shot = key;
    camera.position.set(...toScene(shot.position));
    camera.fov = shot.fovDeg;
    const distance = camera.position.distanceTo(new THREE.Vector3(...toScene(shot.target)));
    camera.near = Math.max(0.05, distance / 400);
    camera.far = distance * 30;
    camera.updateProjectionMatrix();
    controls.target.set(...toScene(shot.target));
    controls.update();
    invalidate();
  }, [camera, controls, shot, invalidate]);
  return null;
}

interface LiveProps extends DrillSceneProps {
  frame: RefObject<HTMLDivElement | null>;
  stage: Stage;
  cut: Cut;
  width: number;
  shake: boolean;
}

/** The rig and the hole of the moment. Redrawn while the picture moves. */
function Live({ site, rig, index, reading, bottom_m, running, camera, follow, warningStates, frame, stage, cut, width, shake }: LiveProps) {
  const invalidate = useThree((state) => state.invalidate);
  const hole = site.holes[index]!;
  const motion = useRef<Motion>(START);
  const [shown, setShown] = useState<Shown | null>(null);

  // A message of the server: the picture goes there in a straight line.
  useEffect(() => {
    motion.current = arrive(motion.current, reading, performance.now());
    invalidate();
  }, [reading, invalidate]);

  // Frames are drawn while the hole runs or the picture still moves.
  const moving = shown?.moving ?? true;
  useEffect(() => {
    if (!running && !moving) return;
    const timer = window.setInterval(invalidate, FRAME_MS);
    return () => window.clearInterval(timer);
  }, [running, moving, invalidate]);

  useFrame(() => {
    const next = shownAt(motion.current, performance.now());
    if (!next) return;
    setShown((last) =>
      last && last.md_m === next.md_m && last.state === next.state && last.rods === next.rods && last.stateAge_s === next.stateAge_s && last.moving === next.moving
        ? last
        : next,
    );
  });

  const pose: Pose = useMemo(
    () =>
      poseOf({
        site,
        rig,
        hole,
        md_m: shown?.md_m ?? reading.md_m,
        state: shown?.state ?? reading.state,
        rods: shown?.rods ?? reading.rods,
        stateAge_s: shown ? shown.stateAge_s : null,
        warningStates,
      }),
    [site, rig, hole, shown, reading, warningStates],
  );

  // What the browser tests read of the picture.
  useLayoutEffect(() => {
    const element = frame.current;
    if (!element) return;
    element.dataset.state = pose.state;
    element.dataset.rods = String(pose.rods);
    element.dataset.headTravel = pose.head.travel_m.toFixed(3);
    element.dataset.bit = pose.bit_s_m.toFixed(3);
    element.dataset.adding = pose.adding ? pose.adding.progress.toFixed(2) : "";
    element.dataset.warning = String(pose.warning);
    element.dataset.rotating = String(pose.rotating);
    element.dataset.hammering = String(pose.hammering);
    element.dataset.flushing = String(pose.flushing);
    element.dataset.moved = pose.body.moved_m.toFixed(2);
  }, [pose, frame]);

  // The hole is open as deep as it was drilled, also while the bit is pulled back.
  const depth = Math.max(0, Math.min(hole.length_m, Math.max(bottom_m, pose.pulled ? 0 : pose.bit_s_m)));
  const strip = useMemo(() => holeStrip(cut, hole, depth, width, 0.012), [cut, hole, depth, width]);
  const bit = useMemo<Vec3>(
    () => [Math.round(pose.bit[0] * 100) / 100, Math.round(pose.bit[1] * 100) / 100, Math.round(pose.bit[2] * 100) / 100],
    [pose.bit],
  );
  return (
    <>
      <Camera name={camera} stage={stage} follow={follow} bit={bit} />
      {depth > 0 && <Quad corners={strip} color={HOLE_TONE} order={2} />}
      <RigModel pose={pose} rig={rig} animate={running} shake={shake} stringScale={width / rig.bit_diameter_m} />
    </>
  );
}

function reducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

export default function DrillScene(props: DrillSceneProps) {
  const { site, rig, index, ends } = props;
  const frame = useRef<HTMLDivElement>(null);
  const hole = site.holes[Math.min(index, site.holes.length - 1)]!;
  const cut = useMemo(() => cutOf(site, hole), [site, hole]);
  const panels = useMemo(() => sitePanels(site, rig, cut), [site, rig, cut]);
  const width = Math.max(rig.bit_diameter_m, LEAST_HOLE_M);
  const stage = useMemo<Stage>(() => {
    const pose = poseOf({ site, rig, hole, md_m: null, state: "POSITION" });
    const toe = [0, 1, 2].map((k) => hole.collar_m[k]! + hole.direction[k]! * hole.length_m) as Vec3;
    return { rig, pose, normal: cut.normal, right: cut.right, toe, around: panels.flatMap((panel) => panel.corners) };
  }, [site, rig, hole, cut, panels]);
  const [shake] = useState(() => !reducedMotion());
  // Rock view: the cut shows the rock once the server has sent it; "drilled" shows it
  // as far as the hole in progress and the holes on this cut that are over have gone.
  const { rockView, rock, bottom_m } = props;
  const shownRock = rockView === "hidden" ? null : rock;
  const drilled = useMemo<Drilled[] | null>(() => {
    if (rockView !== "drilled") return null;
    const radial = site.kind === "fan";
    const of = (item: Site["holes"][number], depth_m: number): Drilled => ({
      collar: item.collar_m as Vec3,
      direction: item.direction as Vec3,
      depth_m,
      radial,
    });
    return site.holes.flatMap((item) => {
      if (item.hole_id === hole.hole_id) return [of(item, Math.max(0, bottom_m))];
      const end = ends[item.hole_id];
      return end !== undefined && end > 0 && onCut(cut, item) ? [of(item, end)] : [];
    });
  }, [rockView, site, hole, cut, ends, bottom_m]);

  return (
    <div
      className="drill-scene"
      ref={frame}
      data-testid="scene"
      data-hole={hole.hole_id}
      data-camera={props.camera}
      data-follow={props.follow}
      data-site={site.kind}
      data-rig={rig.kind}
      data-shake={shake}
      data-rock={rockView}
      data-rock-drawn={shownRock != null}
    >
      <Canvas
        flat
        frameloop="demand"
        dpr={[1, 2]}
        camera={{ fov: 30, position: [0, 0, 10] }}
        gl={{ antialias: true, preserveDrawingBuffer: true }}
        onCreated={({ gl }) => gl.setClearColor(BACKGROUND)}
      >
        <OrbitControls makeDefault enableDamping={false} />
        <ambientLight intensity={1.5} />
        <directionalLight position={[6, 12, 8]} intensity={2.2} />
        <directionalLight position={[-8, 5, -6]} intensity={0.7} />
        <SiteShape panels={panels} rock={shownRock} colors={props.rockColors} holes={drilled} />
        {site.holes.map((other) => {
          if (other.hole_id === hole.hole_id) return null;
          const end = ends[other.hole_id];
          if (!onCut(cut, other)) return null;
          // A hole that is over is open to its depth; one to come is a faint line.
          return end !== undefined ? (
            end > 0 && <Quad key={other.hole_id} corners={holeStrip(cut, other, end, width, 0.012)} color={HOLE_TONE} order={2} />
          ) : (
            <Quad key={other.hole_id} corners={holeStrip(cut, other, other.length_m, width * 0.35, 0.012)} color={TONES.light} opacity={0.22} order={1} />
          );
        })}
        <Quad corners={holeStrip(cut, hole, hole.length_m, width * 0.35, 0.011)} color={TONES.light} opacity={0.22} order={1} />
        {site.holes.map((other) => (
          <Collar key={other.hole_id} hole={other} radius={width / 2} current={other.hole_id === hole.hole_id} />
        ))}
        <Live {...props} index={Math.min(index, site.holes.length - 1)} frame={frame} stage={stage} cut={cut} width={width} shake={shake} />
      </Canvas>
    </div>
  );
}
