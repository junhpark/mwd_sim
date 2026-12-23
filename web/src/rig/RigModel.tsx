// The rig as a picture: a carrier, a boom (jumbo and longhole rig), the feed (the
// mast of a surface rig), the rotary head or drifter, the rod string and the bit.
// Put together from boxes, cylinders and extrusions; the shapes are generic and do
// not follow any machine. Where things are is the pose (pose.ts); this file only
// draws it. For use inside a <Canvas>, in the axes of the scene (grid.ts, toScene).

import { useFrame } from "@react-three/fiber";
import { type ReactNode, useMemo, useRef } from "react";
import * as THREE from "three";

import type { Schemas } from "../api/client";
import { toScene } from "../scene/grid";
import { GAP_M, type Pose, type Vec3 } from "./pose";
import { type Tone, TONES } from "./tones";

type Rig = Schemas["Rig"];

export const SPIN_RAD_S = 5; // how fast the string is drawn turning: a display rate
export const SHAKE_HZ = 9; // of the hammer: a display rate, not the blow frequency
export const SHAKE_M = 0.012;

export interface RigModelProps {
  pose: Pose;
  rig: Rig;
  /** Turning and hammering are drawn moving. Off: a still picture. */
  animate?: boolean;
  /** The hammer shakes (off for "reduce motion"). */
  shake?: boolean;
  /** Rods and bit are drawn this much thicker than they are. */
  stringScale?: number;
}

type Materials = Record<Tone, THREE.MeshStandardMaterial>;

function useMaterials(): Materials {
  return useMemo(() => {
    const made = {} as Materials;
    for (const tone of Object.keys(TONES) as Tone[]) {
      made[tone] = new THREE.MeshStandardMaterial({ color: TONES[tone], roughness: 0.85, metalness: 0.05 });
    }
    made.accent.emissive = new THREE.Color(TONES.accent);
    made.accent.emissiveIntensity = 0.25;
    return made;
  }, []);
}

/** A frame with its origin at `origin` and its x and y axes along two directions of ENU. */
function frameOf(origin: Vec3, x: Vec3, y: Vec3): THREE.Matrix4 {
  const ex = new THREE.Vector3(...toScene(x)).normalize();
  const ey = new THREE.Vector3(...toScene(y)).normalize();
  const ez = new THREE.Vector3().crossVectors(ex, ey).normalize();
  return new THREE.Matrix4().makeBasis(ex, ey, ez).setPosition(...toScene(origin));
}

function Framed({ matrix, children }: { matrix: THREE.Matrix4; children: ReactNode }) {
  return (
    <group matrix={matrix} matrixAutoUpdate={false}>
      {children}
    </group>
  );
}

interface Shape {
  m: Materials;
  tone: Tone;
}

function Box({ m, tone, size, at }: Shape & { size: Vec3; at: Vec3 }) {
  return (
    <mesh position={at} material={m[tone]}>
      <boxGeometry args={size} />
    </mesh>
  );
}

/** A cylinder between two points of the local frame. */
function Tube({ m, tone, from, to, radius, sides = 20 }: Shape & { from: Vec3; to: Vec3; radius: number; sides?: number }) {
  const a = new THREE.Vector3(...from);
  const b = new THREE.Vector3(...to);
  const length = a.distanceTo(b);
  if (length < 1e-6) return null;
  const turn = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
  return (
    <mesh position={a.clone().add(b).multiplyScalar(0.5)} quaternion={turn} material={m[tone]}>
      <cylinderGeometry args={[radius, radius, length, sides]} />
    </mesh>
  );
}

/** An outline in the x-y plane of the local frame, pushed out along z around z = 0. */
function Prism({ m, tone, outline, depth, at = [0, 0, 0] }: Shape & { outline: [number, number][]; depth: number; at?: Vec3 }) {
  const geometry = useMemo(() => {
    const shape = new THREE.Shape(outline.map(([x, y]) => new THREE.Vector2(x, y)));
    const made = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false });
    made.translate(0, 0, -depth / 2);
    return made;
  }, [outline, depth]);
  return <mesh position={at} geometry={geometry} material={m[tone]} />;
}

function Wheel({ m, at, radius, width }: { m: Materials; at: Vec3; radius: number; width: number }) {
  return (
    <>
      <Tube m={m} tone="dark" from={[at[0], at[1], at[2] - width / 2]} to={[at[0], at[1], at[2] + width / 2]} radius={radius} sides={24} />
      <Tube m={m} tone="mid" from={[at[0], at[1], at[2] - width / 2 - 0.02]} to={[at[0], at[1], at[2] + width / 2 + 0.02]} radius={radius * 0.45} />
    </>
  );
}

function Lamp({ m, at, lit }: { m: Materials; at: Vec3; lit: boolean }) {
  return (
    <group position={at}>
      <mesh material={m.mid} position={[0, 0.04, 0]}>
        <cylinderGeometry args={[0.14, 0.14, 0.08, 16]} />
      </mesh>
      <mesh position={[0, 0.2, 0]} userData={{ lamp: lit }}>
        <cylinderGeometry args={[0.11, 0.11, 0.24, 16]} />
        {lit ? <meshBasicMaterial color={TONES.accent} toneMapped={false} /> : <meshStandardMaterial color={TONES.lampOff} />}
      </mesh>
    </group>
  );
}

// The carriers. Local axes: x forward, y up, z to the right; the origin is on the
// ground under the front end.

const CAB_SIDE: [number, number][] = [
  [-1.7, 0],
  [0, 0],
  [0, 0.75],
  [-0.45, 1.65],
  [-1.7, 1.65],
];
const HOOD_SIDE: [number, number][] = [
  [-1, 0],
  [0, 0],
  [0, 0.55],
  [-0.5, 0.95],
  [-1, 0.95],
];

function SurfaceCarrier({ m, size, lit }: { m: Materials; size: number[]; lit: boolean }) {
  const [length, width, height] = size as [number, number, number];
  const track = 0.62;
  const deck = track + 0.12;
  const house = height - deck - 0.25;
  const side = width / 2 - track / 2;
  return (
    <>
      {[-side, side].map((z) => (
        <group key={z}>
          <Box m={m} tone="dark" size={[length * 0.8, 0.7, track]} at={[-length * 0.48, 0.35, z]} />
          <Tube m={m} tone="dark" from={[-length * 0.08, 0.35, z - track / 2]} to={[-length * 0.08, 0.35, z + track / 2]} radius={0.35} />
          <Tube m={m} tone="dark" from={[-length * 0.88, 0.35, z - track / 2]} to={[-length * 0.88, 0.35, z + track / 2]} radius={0.35} />
        </group>
      ))}
      <Box m={m} tone="mid" size={[length * 0.96, 0.25, width - 0.3]} at={[-length * 0.5, deck + 0.125, 0]} />
      {/* The machinery house at the rear, the cab at the front on the right. */}
      <Box m={m} tone="light" size={[length * 0.56, house, width - 0.7]} at={[-length * 0.68, deck + 0.25 + house / 2, 0]} />
      <Box m={m} tone="mid" size={[length * 0.5, 0.12, width - 0.5]} at={[-length * 0.68, deck + 0.31 + house, 0]} />
      <Prism m={m} tone="pale" outline={CAB_SIDE} depth={1.35} at={[-0.9, deck + 0.25, width / 2 - 0.85]} />
      <Box m={m} tone="glass" size={[0.9, 0.7, 1.37]} at={[-1.75, deck + 1.35, width / 2 - 0.85]} />
      {/* What holds the mast. */}
      <Box m={m} tone="mid" size={[1.5, 0.45, 1.3]} at={[-0.15, deck + 0.45, -0.3]} />
      <Lamp m={m} at={[-2.1, deck + 1.9, width / 2 - 0.85]} lit={lit} />
    </>
  );
}

function WheelCarrier({ m, size, lit, pivotHeight, long }: { m: Materials; size: number[]; lit: boolean; pivotHeight: number; long: boolean }) {
  const [length, width, height] = size as [number, number, number];
  const radius = 0.55;
  const z = width / 2 - 0.22;
  const floor = 0.55; // of the frame, above the ground
  const frame = 0.75;
  const top = floor + frame;
  return (
    <>
      {[-1.35, -length + 1.35].flatMap((x) => [-z, z].map((side) => <Wheel key={`${x}:${side}`} m={m} at={[x, radius, side]} radius={radius} width={0.44} />))}
      <Box m={m} tone="mid" size={[length - 0.5, frame, width - 0.9]} at={[-length / 2 - 0.25, floor + frame / 2, 0]} />
      {/* The power pack at the rear under a sloped hood, the operator's place before it. */}
      <Box m={m} tone="light" size={[length * 0.34, height - top - 0.5, width - 0.5]} at={[-length * 0.8, top + (height - top - 0.5) / 2, 0]} />
      <Prism m={m} tone="light" outline={HOOD_SIDE} depth={width - 0.7} at={[-length * 0.5, top, 0]} />
      {[-0.1, -1.7].flatMap((x) => [-1, 1].map((side) => <Box key={`${x}:${side}`} m={m} tone="mid" size={[0.09, height - top, 0.09]} at={[-length * 0.3 + x, top + (height - top) / 2, side * (width / 2 - 0.3)]} />))}
      <Box m={m} tone="pale" size={[2.0, 0.1, width - 0.3]} at={[-length * 0.3 - 0.9, height + 0.05, 0]} />
      <Box m={m} tone="glass" size={[0.5, 0.75, 0.6]} at={[-length * 0.3 - 1.1, top + 0.375, 0]} />
      {/* The column that the boom turns on, and the jacks beside it. */}
      <Box m={m} tone="mid" size={[0.7, pivotHeight - floor + 0.2, 0.7]} at={[-0.35, floor + (pivotHeight - floor + 0.2) / 2, 0]} />
      {[-1, 1].map((side) => (
        <Box key={side} m={m} tone="dark" size={[0.22, floor + 0.1, 0.22]} at={[-0.9, (floor + 0.1) / 2, side * (width / 2 - 0.25)]} />
      ))}
      {long && <Box m={m} tone="dark" size={[0.22, floor + 0.1, 0.22]} at={[-length + 0.4, (floor + 0.1) / 2, 0]} />}
      <Lamp m={m} at={[-length * 0.3 - 1.5, height + 0.1, 0]} lit={lit} />
    </>
  );
}

/** The boom in the axes of the scene: a telescope from the pivot to the feed. */
function BoomShape({ m, pose, base }: { m: Materials; pose: Pose; base: number }) {
  const boom = pose.boom;
  if (!boom) return null;
  const from = toScene(boom.pivot);
  const to = toScene(boom.mount);
  const length = Math.hypot(to[0] - from[0], to[1] - from[1], to[2] - from[2]);
  const outer = Math.min(base, length) * 0.8;
  const mid = from.map((value, k) => value + ((to[k]! - value) * outer) / Math.max(length, 1e-6)) as Vec3;
  return (
    <>
      <mesh position={from} material={m.mid}>
        <sphereGeometry args={[0.3, 20, 14]} />
      </mesh>
      <Tube m={m} tone="light" from={from} to={mid} radius={0.17} />
      <Tube m={m} tone="pale" from={mid} to={to} radius={0.115} />
      <mesh position={to} material={m.mid}>
        <sphereGeometry args={[0.24, 20, 14]} />
      </mesh>
    </>
  );
}

export function RigModel({ pose, rig, animate = false, shake = true, stringScale = 1 }: RigModelProps) {
  const m = useMaterials();
  const spin = useRef<THREE.Group>(null);
  const hammer = useRef<THREE.Group>(null);
  const surface = rig.kind === "surface";
  const dth = rig.method === "DTH";

  // The string turns and the hammer shakes at fixed display rates.
  useFrame((state, delta) => {
    if (spin.current && animate && pose.rotating) spin.current.rotation.x += delta * SPIN_RAD_S;
    if (hammer.current) {
      const on = animate && shake && pose.hammering;
      hammer.current.position.x = on ? SHAKE_M * Math.sin(state.clock.elapsedTime * 2 * Math.PI * SHAKE_HZ) : 0;
    }
  });

  const body = useMemo(() => frameOf(pose.body.origin, pose.body.forward, [0, 0, 1]), [pose.body]);
  const feed = useMemo(() => frameOf(pose.feed.front, pose.feed.direction, pose.feed.side), [pose.feed]);

  // Along the feed, x is the distance into the rock from the front end of the feed.
  const x = (s: number) => s + GAP_M;
  const length = pose.feed.length_m;
  const bitRadius = (rig.bit_diameter_m / 2) * stringScale;
  const rodRadius = Math.max(bitRadius * 0.62, 0.018 * stringScale);
  const bitLength = Math.max(2.2 * bitRadius, 0.12);
  const offset = surface ? 0.55 : 0.3; // of the beam from the string
  const headSize: Vec3 = surface ? [0.95, 0.8, 1.0] : [0.8, 0.42, 0.46];
  const top = x(pose.string.top_s_m);
  const bit = x(pose.bit_s_m);
  const head = x(pose.head.s_m);
  const rungs = Math.max(2, Math.round(length / 1.4));
  const joints = pose.string.joints_s_m.map(x);
  const ends = [bit, ...joints, top];

  return (
    <group userData={{ rig: rig.kind }}>
      <Framed matrix={body}>
        {surface ? (
          <SurfaceCarrier m={m} size={rig.display.body_m} lit={pose.warning} />
        ) : (
          <WheelCarrier
            m={m}
            size={rig.display.body_m}
            lit={pose.warning}
            pivotHeight={pose.boom ? pose.boom.pivot[2] - pose.body.origin[2] : 1.5}
            long={rig.kind === "longhole"}
          />
        )}
      </Framed>
      <BoomShape m={m} pose={pose} base={rig.display.boom_length_m} />
      <Framed matrix={feed}>
        {surface ? (
          <>
            {/* A mast: two rails with rungs, a table at the foot and a crown at the top. */}
            {[-0.6, 0.6].map((z) => (
              <Box key={z} m={m} tone="light" size={[length, 0.2, 0.2]} at={[-length / 2, offset + 0.3, z]} />
            ))}
            {Array.from({ length: rungs }, (_, k) => (
              <Box key={k} m={m} tone="mid" size={[0.1, 0.1, 1.2]} at={[-((k + 0.5) * length) / rungs, offset + 0.3, 0]} />
            ))}
            <Box m={m} tone="mid" size={[0.3, 1.0, 1.5]} at={[-length - 0.15, offset - 0.05, 0]} />
            <Box m={m} tone="mid" size={[0.22, offset + 0.75, 1.6]} at={[-0.11, (offset + 0.45) / 2 - 0.15, 0]} />
          </>
        ) : (
          <>
            <Box m={m} tone="light" size={[length, 0.2, 0.26]} at={[-length / 2, offset, 0]} />
            <Box m={m} tone="mid" size={[0.14, offset + 0.3, 0.34]} at={[-0.07, offset / 2, 0]} />
            <Box m={m} tone="mid" size={[0.14, offset + 0.2, 0.3]} at={[-length + 0.07, offset / 2 + 0.05, 0]} />
            <Box m={m} tone="mid" size={[0.5, 0.3, 0.4]} at={[-length * 0.5, offset + 0.2, 0]} />
          </>
        )}
        {/* The rotary head or drifter on its slide. */}
        <group position={[head, 0, 0]} userData={{ part: "head" }}>
          <group ref={dth ? undefined : hammer}>
            <Box m={m} tone="accent" size={headSize} at={[-headSize[0] / 2 + 0.25, 0, 0]} />
            <Box m={m} tone="mid" size={[headSize[0] * 0.7, offset, headSize[2] * 0.7]} at={[-headSize[0] / 2 + 0.25, offset / 2, 0]} />
            <Tube m={m} tone="mid" from={[0.25, 0, 0]} to={[top - head, 0, 0]} radius={rodRadius * 1.25} />
          </group>
        </group>
        {/* The string: rods from the top to the bit, a coupling at every connection. */}
        <group ref={spin} userData={{ part: "string" }}>
          {ends.slice(0, -1).map((end, k) => (
            <group key={k}>
              <Tube m={m} tone="pale" from={[ends[k + 1]!, 0, 0]} to={[end, 0, 0]} radius={rodRadius} />
              {/* A flat along the rod: it shows the turning. */}
              <Box m={m} tone="mid" size={[Math.abs(end - ends[k + 1]!) * 0.92, rodRadius * 2.06, rodRadius * 0.5]} at={[(end + ends[k + 1]!) / 2, 0, 0]} />
            </group>
          ))}
          {joints.map((joint, k) => (
            <Tube key={k} m={m} tone="mid" from={[joint - 0.09, 0, 0]} to={[joint + 0.09, 0, 0]} radius={Math.min(rodRadius * 1.45, bitRadius * 0.95)} />
          ))}
          <group ref={dth ? hammer : undefined}>
            {dth && <Tube m={m} tone="light" from={[bit - bitLength - 0.9, 0, 0]} to={[bit - bitLength, 0, 0]} radius={bitRadius * 0.9} />}
            <Tube m={m} tone="mid" from={[bit - bitLength, 0, 0]} to={[bit, 0, 0]} radius={bitRadius} />
            <Box m={m} tone="dark" size={[bitLength * 0.5, bitRadius * 2.04, bitRadius * 0.5]} at={[bit - bitLength * 0.25, 0, 0]} />
          </group>
        </group>
        {/* A rod on its way into the string. */}
        {pose.adding && (
          <Tube
            m={m}
            tone="pale"
            from={[top - (rig.rod_length_m ?? 0), 0, (1 - pose.adding.progress) * 0.9]}
            to={[top, 0, (1 - pose.adding.progress) * 0.9]}
            radius={rodRadius}
          />
        )}
        {/* Flushing only: rings of cuttings and air at the mouth of the hole. */}
        {pose.flushing &&
          [0, 1, 2].map((k) => (
            <mesh key={k} position={[GAP_M - 0.04 - k * 0.09, 0, 0]} rotation={[0, Math.PI / 2, 0]} userData={{ part: "flush" }}>
              <torusGeometry args={[bitRadius * (1.6 + k * 0.9), bitRadius * 0.22 + 0.01, 8, 28]} />
              <meshBasicMaterial color={TONES.pale} transparent opacity={0.75 - k * 0.2} toneMapped={false} />
            </mesh>
          ))}
      </Framed>
    </group>
  );
}
