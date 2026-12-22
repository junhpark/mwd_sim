// The 3D picture: rock sections, structures, hole paths and the bit. It only draws
// what it is given; colours and positions are worked out by the pure modules.

import { Line, OrbitControls } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { type RefObject, useEffect, useLayoutEffect, useMemo } from "react";
import * as THREE from "three";

import { hexToRgb, type RGB } from "./colors";
import { disc, type HoleLine, planeInBox } from "./geometry";
import { type Grid, gridBox, paintSection, type SectionAxis, sectionCorners, sectionValues, toScene, type Vec3 } from "./grid";

export interface Rock {
  grid: Grid;
  field: ArrayLike<number>;
  voids: ArrayLike<number> | null;
  colorOf: (value: number) => RGB;
  voidColor: RGB;
}

export interface Structure {
  type: string;
  center_m?: number[] | null;
  radii_m?: number[] | null;
  normal?: number[] | null;
  radius_m?: number | null;
}

export type ViewName = "iso" | "top" | "south" | "east";

export interface SceneColors {
  ink: string;
  axis: string;
  surface: string;
  bit: string;
  line: string; // a hole without values
  blank: string; // a blank value on a hole
  structures: Record<string, string>;
}

/** What the page reads from the picture: where a point of ENU lies on the screen. */
export interface SceneHandle {
  project: (point: Vec3) => [number, number] | null;
}

export interface SceneProps {
  bounds: [Vec3, Vec3];
  rock: Rock | null;
  sections: { axis: SectionAxis; index: number }[];
  structures: Structure[];
  lines: HoleLine[];
  lineColor: ((value: number) => RGB) | null;
  selected: string | null;
  bit: Vec3 | null;
  view: { name: ViewName; nonce: number };
  colors: SceneColors;
  axisLabels: string[];
  handle: RefObject<SceneHandle | null>;
}

const FOV_DEG = 30;
const LABEL_PX = 16;
// Direction from the middle of the scene to the camera, in ENU.
const VIEW_FROM: Record<ViewName, Vec3> = {
  iso: [-0.75, -1.25, 0.8],
  top: [0, -0.0005, 1],
  south: [0, -1, 0],
  east: [1, 0, 0],
};

const linear = ([r, g, b]: RGB): [number, number, number] => {
  const color = new THREE.Color().setRGB(r / 255, g / 255, b / 255, THREE.SRGBColorSpace);
  return [color.r, color.g, color.b];
};

function Section({ rock, axis, index }: { rock: Rock; axis: SectionAxis; index: number }) {
  const texture = useMemo(() => {
    const { grid, field, voids, colorOf, voidColor } = rock;
    const { width, height, values } = sectionValues(field, grid.shape, axis, index);
    const voidValues = voids ? sectionValues(voids, grid.shape, axis, index).values : null;
    const made = new THREE.DataTexture(
      paintSection(values, colorOf, voidValues, voidColor),
      width,
      height,
      THREE.RGBAFormat,
    );
    made.colorSpace = THREE.SRGBColorSpace;
    made.magFilter = THREE.NearestFilter;
    made.minFilter = THREE.LinearFilter;
    made.needsUpdate = true;
    return made;
  }, [rock, axis, index]);
  useEffect(() => () => texture.dispose(), [texture]);

  const geometry = useMemo(() => {
    const made = new THREE.BufferGeometry();
    const corners = sectionCorners(rock.grid, axis, index).map(toScene);
    made.setAttribute("position", new THREE.Float32BufferAttribute(corners.flat(), 3));
    made.setAttribute("uv", new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2));
    made.setIndex([0, 1, 2, 0, 2, 3]);
    return made;
  }, [rock.grid, axis, index]);
  useEffect(() => () => geometry.dispose(), [geometry]);

  return (
    <mesh geometry={geometry}>
      <meshBasicMaterial map={texture} side={THREE.DoubleSide} toneMapped={false} />
    </mesh>
  );
}

function Polygon({ corners, color }: { corners: Vec3[]; color: string }) {
  const points = useMemo(() => corners.map(toScene), [corners]);
  const geometry = useMemo(() => {
    const made = new THREE.BufferGeometry();
    made.setAttribute("position", new THREE.Float32BufferAttribute(points.flat(), 3));
    const index: number[] = [];
    for (let i = 1; i + 1 < points.length; i++) index.push(0, i, i + 1);
    made.setIndex(index);
    return made;
  }, [points]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  if (points.length < 3) return null;
  return (
    <>
      <mesh geometry={geometry} renderOrder={2}>
        <meshBasicMaterial
          color={color}
          side={THREE.DoubleSide}
          transparent
          opacity={0.3}
          depthWrite={false}
          toneMapped={false}
        />
      </mesh>
      <Line
        points={[...points, points[0]!]}
        color={color}
        lineWidth={1.5}
        transparent
        depthTest={false}
        renderOrder={3}
      />
    </>
  );
}

function StructureShape({
  item,
  box,
  colors,
}: {
  item: Structure;
  box: [Vec3, Vec3];
  colors: SceneColors;
}) {
  const centre = item.center_m as Vec3 | undefined;
  const color = colors.structures[item.type] ?? colors.ink;
  if (!centre) return null;
  if (item.type === "void" && item.radii_m) {
    const [re, rn, ru] = item.radii_m as Vec3;
    return (
      <group position={toScene(centre)} scale={[re, ru, rn]}>
        <mesh renderOrder={2}>
          <sphereGeometry args={[1, 28, 18]} />
          <meshBasicMaterial color={color} transparent opacity={0.3} depthWrite={false} toneMapped={false} />
        </mesh>
        <mesh renderOrder={3}>
          <sphereGeometry args={[1, 14, 9]} />
          <meshBasicMaterial color={color} wireframe transparent opacity={0.55} depthTest={false} toneMapped={false} />
        </mesh>
      </group>
    );
  }
  const normal = item.normal as Vec3 | undefined;
  if (!normal) return null;
  const corners =
    item.radius_m != null ? disc(centre, normal, item.radius_m) : planeInBox(centre, normal, box[0], box[1]);
  return <Polygon corners={corners} color={color} />;
}

function Hole({
  line,
  lineColor,
  selected,
  colors,
}: {
  line: HoleLine;
  lineColor: ((value: number) => RGB) | null;
  selected: boolean;
  colors: SceneColors;
}) {
  const points = useMemo(() => line.points.map(toScene), [line]);
  const vertexColors = useMemo(() => {
    if (!lineColor) return undefined;
    const blank = linear(hexToRgb(colors.blank));
    return line.values.map((value) => (Number.isNaN(value) ? blank : linear(lineColor(value))));
  }, [line, lineColor, colors.blank]);
  return (
    <>
      {/* A casing in the surface colour keeps the line apart from the rock behind it. */}
      <Line
        points={points}
        color={selected ? colors.ink : colors.surface}
        lineWidth={selected ? 9 : 5}
        transparent
        opacity={selected ? 1 : 0.85}
        depthTest={false}
        renderOrder={selected ? 5 : 3}
      />
      <Line
        points={points}
        color={vertexColors ? "#ffffff" : colors.line}
        vertexColors={vertexColors}
        lineWidth={selected ? 5 : 3}
        transparent
        depthTest={false}
        renderOrder={selected ? 6 : 4}
      />
    </>
  );
}

/** A short text that keeps its size on the screen, drawn as a sprite. */
function Label({ at, text, strong, colors }: { at: Vec3; text: string; strong?: boolean; colors: SceneColors }) {
  const size = useThree((state) => state.size);
  const made = useMemo(() => {
    const scale = 2; // drawn at twice the size for sharp text
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d")!;
    const font = `${strong ? 600 : 400} ${11 * scale}px system-ui, -apple-system, "Segoe UI", sans-serif`;
    ctx.font = font;
    const width = Math.ceil(ctx.measureText(text).width) + 10 * scale;
    const height = LABEL_PX * scale;
    canvas.width = width;
    canvas.height = height;
    ctx.fillStyle = strong ? colors.ink : "rgba(255, 255, 255, 0.8)";
    ctx.beginPath();
    ctx.roundRect(0, 0, width, height, 3 * scale);
    ctx.fill();
    ctx.font = font;
    ctx.fillStyle = strong ? "#ffffff" : colors.ink;
    ctx.textBaseline = "middle";
    ctx.fillText(text, 5 * scale, height / 2 + scale);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    return { texture, aspect: width / height };
  }, [text, strong, colors.ink]);
  useEffect(() => () => made.texture.dispose(), [made]);
  // Without size attenuation a sprite is drawn as if it were at distance 1.
  const height = (LABEL_PX / Math.max(1, size.height)) * 2 * Math.tan(THREE.MathUtils.degToRad(FOV_DEG / 2));
  return (
    <sprite
      position={toScene(at)}
      scale={[height * made.aspect, height, 1]}
      center={strong ? [-0.12, -0.25] : [0.5, 0.5]}
      renderOrder={11}
    >
      <spriteMaterial map={made.texture} sizeAttenuation={false} depthTest={false} transparent toneMapped={false} />
    </sprite>
  );
}

/** Places the camera for a named view so that the whole scene fits. */
function Rig({ bounds, view, handle }: Pick<SceneProps, "bounds" | "view" | "handle">) {
  const camera = useThree((state) => state.camera) as THREE.PerspectiveCamera;
  const size = useThree((state) => state.size);
  const controls = useThree((state) => state.controls) as unknown as {
    target: THREE.Vector3;
    update: () => void;
  } | null;
  const invalidate = useThree((state) => state.invalidate);
  const [low, high] = bounds;
  const key = `${low.join(",")}|${high.join(",")}`;

  useLayoutEffect(() => {
    const centre = toScene(low.map((v, k) => (v + high[k]!) / 2) as Vec3);
    const radius = Math.max(1e-3, Math.hypot(...high.map((v, k) => v - low[k]!)) / 2);
    const half = THREE.MathUtils.degToRad(FOV_DEG / 2);
    const halfAcross = Math.atan(Math.tan(half) * Math.min(1, size.width / Math.max(1, size.height)));
    const distance = (radius / Math.sin(halfAcross)) * 1.02;
    const from = new THREE.Vector3(...toScene(VIEW_FROM[view.name])).normalize();
    camera.position.set(centre[0], centre[1], centre[2]).addScaledVector(from, distance);
    camera.near = distance / 200;
    camera.far = distance * 20;
    camera.updateProjectionMatrix();
    if (controls) {
      controls.target.set(...centre);
      controls.update();
    } else {
      camera.lookAt(...centre);
    }
    invalidate();
    // The size is left out on purpose: resizing the panel keeps the view of the user.
  }, [key, view.name, view.nonce, controls, camera, invalidate]);

  useEffect(() => {
    handle.current = {
      project: (point) => {
        camera.updateMatrixWorld();
        const at = new THREE.Vector3(...toScene(point)).project(camera);
        if (at.z < -1 || at.z > 1) return null;
        return [((at.x + 1) / 2) * size.width, ((1 - at.y) / 2) * size.height];
      },
    };
    return () => {
      handle.current = null;
    };
  }, [camera, size, handle]);
  return null;
}

function Frame({ bounds, colors, labels }: { bounds: [Vec3, Vec3]; colors: SceneColors; labels: string[] }) {
  const [low, high] = bounds;
  const geometry = useMemo(() => {
    const size = toScene(high.map((v, k) => v - low[k]!) as Vec3).map(Math.abs) as Vec3;
    const box = new THREE.BoxGeometry(...size);
    const edges = new THREE.EdgesGeometry(box);
    box.dispose();
    return edges;
  }, [low, high]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  const centre = toScene(low.map((v, k) => (v + high[k]!) / 2) as Vec3);
  const length = 0.14 * Math.max(...high.map((v, k) => v - low[k]!));
  const arrows: Vec3[] = [
    [low[0] + length, low[1], low[2]],
    [low[0], low[1] + length, low[2]],
    [low[0], low[1], low[2] + length],
  ];
  return (
    <>
      <lineSegments geometry={geometry} position={centre}>
        <lineBasicMaterial color={colors.axis} toneMapped={false} />
      </lineSegments>
      {arrows.map((end, k) => (
        <group key={k}>
          <Line
            points={[toScene(low), toScene(end)]}
            color={colors.ink}
            lineWidth={2}
            transparent
            depthTest={false}
            renderOrder={8}
          />
          <Label at={end} text={labels[k] ?? ""} colors={colors} />
        </group>
      ))}
    </>
  );
}

export default function Scene(props: SceneProps) {
  const { bounds, rock, sections, structures, lines, lineColor, selected, bit, colors } = props;
  const selectedLine = lines.find((line) => line.holeId === selected) ?? null;
  const radius = Math.hypot(...bounds[1].map((v, k) => v - bounds[0][k]!)) / 2;
  const box = rock ? gridBox(rock.grid) : bounds;
  return (
    <Canvas
      flat
      frameloop="demand"
      dpr={[1, 2]}
      camera={{ fov: FOV_DEG, position: [0, 0, 10] }}
      gl={{ antialias: true, preserveDrawingBuffer: true }}
      onCreated={({ gl }) => gl.setClearColor(colors.surface)}
    >
      <OrbitControls makeDefault enableDamping={false} />
      <Rig bounds={bounds} view={props.view} handle={props.handle} />
      <Frame bounds={bounds} colors={colors} labels={props.axisLabels} />
      {rock &&
        sections.map((section) => (
          <Section key={section.axis} rock={rock} axis={section.axis} index={section.index} />
        ))}
      {rock &&
        structures.map((item, index) => (
          <StructureShape key={index} item={item} box={box} colors={colors} />
        ))}
      {lines.map((line) => (
        <Hole
          key={line.holeId}
          line={line}
          lineColor={lineColor}
          selected={line.holeId === selected}
          colors={colors}
        />
      ))}
      {selectedLine && (
        <Label at={selectedLine.points[0]!} text={selectedLine.holeId} strong colors={colors} />
      )}
      {bit && (
        <group position={toScene(bit)}>
          <mesh renderOrder={9}>
            <sphereGeometry args={[radius * 0.02, 20, 14]} />
            <meshBasicMaterial color={colors.surface} transparent depthTest={false} toneMapped={false} />
          </mesh>
          <mesh renderOrder={10}>
            <sphereGeometry args={[radius * 0.014, 20, 14]} />
            <meshBasicMaterial color={colors.bit} transparent depthTest={false} toneMapped={false} />
          </mesh>
        </group>
      )}
    </Canvas>
  );
}
