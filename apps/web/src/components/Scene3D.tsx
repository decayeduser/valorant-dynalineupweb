"use client";

import React, { Suspense, useEffect, useMemo, useRef } from "react";
import { Canvas, ThreeEvent, useFrame, useThree } from "@react-three/fiber";
import { Html, Line, OrbitControls, useGLTF } from "@react-three/drei";
import * as THREE from "three";
import type {
  LineupSolution,
  MapDetail,
  SimulateResponse,
  SpotSolveSummary,
  StandingSpot,
  Vec3,
} from "@dvalolineup/api-types";
import { publicAssetUrl, resolveAssetUrl } from "@/lib/api";
import { bounceColor, dirFromAnglesDeg, getValorantVerticalFov } from "@/lib/fov";
import type { CameraMode } from "@/store/useLineupStore";

interface Scene3DProps {
  mapDetail: MapDetail;
  cameraMode: CameraMode;
  showEdges: boolean;
  showSkybox: boolean;
  showAllArcs: boolean;
  selectedTarget: Vec3 | null;
  selectedTargetNormal: Vec3 | null;
  selectedSpotId: string | null;
  hoveredSpotId: string | null;
  targetSummaries: SpotSolveSummary[];
  spotSolutions: LineupSolution[];
  activeSolution: LineupSolution | null;
  effectRadius: number;
  yawDeltaDeg: number;
  pitchDeltaDeg: number;
  simPreview: SimulateResponse | null;
  onSurfaceClick: (point: Vec3, normal: Vec3) => void;
  onSpotClick: (spotId: string) => void;
  onSpotHover: (spotId: string | null) => void;
  adminPlacementMode?: boolean;
}

class GlbErrorBoundary extends React.Component<
  { fallbackUrl: string; children: React.ReactNode; renderFallback: (url: string) => React.ReactNode },
  { hasError: boolean }
> {
  constructor(props: {
    fallbackUrl: string;
    children: React.ReactNode;
    renderFallback: (url: string) => React.ReactNode;
  }) {
    super(props);
    this.state = { hasError: false };
  }
  static getDerivedStateFromError() {
    return { hasError: true };
  }
  componentDidUpdate(prevProps: { fallbackUrl: string }) {
    if (prevProps.fallbackUrl !== this.props.fallbackUrl && this.state.hasError) {
      this.setState({ hasError: false });
    }
  }
  render() {
    if (this.state.hasError) {
      return this.props.renderFallback(this.props.fallbackUrl);
    }
    return this.props.children;
  }
}

/** Stylized atmospheric sky gradient dome for crisp low-poly skyline readability. */
function SkyDome() {
  const mat = useMemo(() => {
    return new THREE.ShaderMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      uniforms: {
        uTop: { value: new THREE.Color("#07111e") },
        uMid: { value: new THREE.Color("#142740") },
        uHorizon: { value: new THREE.Color("#293d54") },
        uGround: { value: new THREE.Color("#090e15") },
      },
      vertexShader: `
        varying vec3 vWorldPos;
        void main() {
          vec4 wp = modelMatrix * vec4(position, 1.0);
          vWorldPos = wp.xyz;
          gl_Position = projectionMatrix * viewMatrix * wp;
        }
      `,
      fragmentShader: `
        uniform vec3 uTop;
        uniform vec3 uMid;
        uniform vec3 uHorizon;
        uniform vec3 uGround;
        varying vec3 vWorldPos;
        void main() {
          float h = normalize(vWorldPos).y;
          vec3 col = mix(uGround, uHorizon, smoothstep(-0.15, 0.02, h));
          col = mix(col, uMid, smoothstep(0.02, 0.32, h));
          col = mix(col, uTop, smoothstep(0.32, 0.85, h));
          gl_FragColor = vec4(col, 1.0);
        }
      `,
    });
  }, []);

  useEffect(() => {
    return () => mat.dispose();
  }, [mat]);

  return (
    <mesh material={mat} renderOrder={-10}>
      <sphereGeometry args={[220, 24, 16]} />
    </mesh>
  );
}

/** Loads visual.glb, applies flat stylized shadows and crisp architectural edge outlines. */
function MapModel({
  url,
  showEdges,
  interactive,
  onSurfaceClick,
}: {
  url: string;
  showEdges: boolean;
  interactive: boolean;
  onSurfaceClick: (point: Vec3, normal: Vec3) => void;
}) {
  const gltf = useGLTF(url);
  const pointerDownPos = useRef<{ x: number; y: number } | null>(null);

  const { sceneClone, edgeObjects } = useMemo(() => {
    const clone = gltf.scene.clone(true);
    const edges: THREE.EdgesGeometry[] = [];
    const lineMat = new THREE.LineBasicMaterial({
      color: new THREE.Color("#090f18"),
      transparent: true,
      opacity: 0.42,
    });

    clone.traverse((obj) => {
      if ((obj as THREE.Mesh).isMesh) {
        const mesh = obj as THREE.Mesh;
        mesh.castShadow = true;
        mesh.receiveShadow = true;
        if (mesh.material) {
          const mat = (mesh.material as THREE.MeshStandardMaterial).clone();
          mat.flatShading = true;
          mat.needsUpdate = true;
          mesh.material = mat;
        }
        const edgeGeo = new THREE.EdgesGeometry(mesh.geometry, 24);
        edges.push(edgeGeo);
        const seg = new THREE.LineSegments(edgeGeo, lineMat);
        seg.name = "__edge_outline";
        seg.raycast = () => {}; // Never intercept target clicks
        mesh.add(seg);
      }
    });

    return { sceneClone: clone, edgeObjects: { edges, lineMat } };
  }, [gltf.scene]);

  useEffect(() => {
    sceneClone.traverse((obj) => {
      if (obj.name === "__edge_outline") {
        obj.visible = showEdges;
      }
    });
  }, [sceneClone, showEdges]);

  useEffect(() => {
    return () => {
      edgeObjects.edges.forEach((g) => g.dispose());
      edgeObjects.lineMat.dispose();
      sceneClone.traverse((obj) => {
        if ((obj as THREE.Mesh).isMesh) {
          const m = (obj as THREE.Mesh).material;
          if (Array.isArray(m)) m.forEach((x) => x.dispose());
          else m?.dispose();
        }
      });
    };
  }, [sceneClone, edgeObjects]);

  const handlePointerDown = (e: ThreeEvent<PointerEvent>) => {
    if (!interactive || e.button !== 0) return;
    pointerDownPos.current = { x: e.clientX, y: e.clientY };
  };

  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    if (!interactive || e.button !== 0) return;
    e.stopPropagation();
    const down = pointerDownPos.current;
    pointerDownPos.current = null;
    if (down) {
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      if (moved > 5) return; // Ignore OrbitControls drag release
    }
    const p = e.point;
    const n = e.face?.normal
      ? e.face.normal.clone().transformDirection(e.object.matrixWorld).normalize()
      : new THREE.Vector3(0, 1, 0);
    onSurfaceClick([p.x, p.y, p.z], [n.x, n.y, n.z]);
  };

  return (
    <primitive
      object={sceneClone}
      onPointerDown={handlePointerDown}
      onClick={handleClick}
    />
  );
}

/** Optional dashed wireframe showing the invisible COL_SKYBOX clip envelope. */
function SkyboxBoundsOverlay({ min, max }: { min: Vec3; max: Vec3 }) {
  const sx = max[0] - min[0];
  const sy = max[1] - min[1];
  const sz = max[2] - min[2];
  const cx = 0.5 * (min[0] + max[0]);
  const cy = 0.5 * (min[1] + max[1]);
  const cz = 0.5 * (min[2] + max[2]);

  const edgesGeo = useMemo(() => {
    const box = new THREE.BoxGeometry(sx, sy, sz);
    const e = new THREE.EdgesGeometry(box);
    box.dispose();
    return e;
  }, [sx, sy, sz]);

  useEffect(() => () => edgesGeo.dispose(), [edgesGeo]);

  return (
    <group position={[cx, cy, cz]}>
      <lineSegments geometry={edgesGeo}>
        <lineBasicMaterial color="#38bdf8" transparent opacity={0.35} />
      </lineSegments>
      <mesh position={[0, sy / 2, 0]} rotation={[-Math.PI / 2, 0, 0]}>
        <planeGeometry args={[sx, sz]} />
        <meshBasicMaterial color="#38bdf8" transparent opacity={0.04} side={THREE.DoubleSide} depthWrite={false} />
      </mesh>
    </group>
  );
}

/** Predefined repeatable standing spot anchor marker. */
function StandingSpotMarker({
  spot,
  summary,
  hasTarget,
  isSelected,
  isHovered,
  hiddenInAim,
  onClick,
  onHover,
}: {
  spot: StandingSpot;
  summary?: SpotSolveSummary;
  hasTarget: boolean;
  isSelected: boolean;
  isHovered: boolean;
  hiddenInAim: boolean;
  onClick: () => void;
  onHover: (hovered: boolean) => void;
}) {
  const ringRef = useRef<THREE.Mesh>(null);

  useFrame(({ clock }) => {
    if (ringRef.current && (isSelected || (summary?.valid && isHovered))) {
      const s = 1.0 + Math.sin(clock.getElapsedTime() * 4.2) * 0.14;
      ringRef.current.scale.set(s, s, 1);
    } else if (ringRef.current) {
      ringRef.current.scale.set(1, 1, 1);
    }
  });

  if (hiddenInAim) return null;

  let color = "#94a3b8";
  let opacity = 0.85;
  if (isSelected) {
    color = "#ff4655";
    opacity = 1.0;
  } else if (hasTarget && summary) {
    if (summary.valid && summary.min_bounces !== null) {
      color = bounceColor(summary.min_bounces);
      opacity = 0.96;
    } else {
      color = "#334155";
      opacity = 0.42;
    }
  } else {
    color = spot.side === "attack" ? "#f87171" : spot.side === "defense" ? "#60a5fa" : "#e2e8f0";
    opacity = 0.85;
  }

  const eyeH = spot.eye_height_stand;
  const activeHeight = isSelected ? eyeH : summary?.valid ? eyeH * 0.85 : eyeH * 0.55;

  return (
    <group position={[spot.position[0], spot.position[1], spot.position[2]]}>
      {/* Ground anchor disc */}
      <mesh
        ref={ringRef}
        position={[0, 0.08, 0]}
        rotation={[-Math.PI / 2, 0, 0]}
        onClick={(e) => {
          e.stopPropagation();
          onClick();
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          document.body.style.cursor = "pointer";
          onHover(true);
        }}
        onPointerOut={() => {
          document.body.style.cursor = "auto";
          onHover(false);
        }}
      >
        <ringGeometry args={[isSelected ? 0.36 : 0.25, isSelected ? 0.62 : 0.48, 24]} />
        <meshBasicMaterial color={color} transparent opacity={opacity} side={THREE.DoubleSide} />
      </mesh>

      {/* Center inner pad */}
      <mesh
        position={[0, 0.06, 0]}
        rotation={[-Math.PI / 2, 0, 0]}
        onClick={(e) => {
          e.stopPropagation();
          onClick();
        }}
      >
        <circleGeometry args={[0.24, 16]} />
        <meshBasicMaterial color={color} transparent opacity={opacity * 0.55} side={THREE.DoubleSide} />
      </mesh>

      {/* Vertical eye-height beacon stem */}
      <mesh position={[0, activeHeight * 0.5 + 0.08, 0]}>
        <cylinderGeometry args={[isSelected ? 0.045 : 0.026, isSelected ? 0.045 : 0.026, activeHeight, 8]} />
        <meshBasicMaterial color={color} transparent opacity={opacity * 0.78} />
      </mesh>

      {/* Floating tactical octahedron head (click target) */}
      <mesh
        position={[0, activeHeight + 0.14, 0]}
        scale={isSelected ? 1.35 : isHovered ? 1.2 : 0.9}
        onClick={(e) => {
          e.stopPropagation();
          onClick();
        }}
        onPointerOver={(e) => {
          e.stopPropagation();
          document.body.style.cursor = "pointer";
          onHover(true);
        }}
        onPointerOut={() => {
          document.body.style.cursor = "auto";
          onHover(false);
        }}
      >
        <octahedronGeometry args={[0.22, 0]} />
        <meshStandardMaterial
          color={color}
          emissive={color}
          emissiveIntensity={isSelected ? 0.85 : summary?.valid ? 0.45 : 0.12}
          roughness={0.3}
          metalness={0.1}
          transparent
          opacity={opacity}
        />
      </mesh>

      {(isHovered || isSelected) && (
        <Html
          position={[0, activeHeight + 0.75, 0]}
          center
          distanceFactor={26}
          style={{ pointerEvents: "none" }}
        >
          <div className="whitespace-nowrap rounded border border-slate-600/80 bg-[#0b121c]/95 px-2.5 py-1 text-[11px] shadow-xl backdrop-blur">
            <div className="flex items-center gap-1.5 font-semibold text-valoSand">
              <span
                className="inline-block h-2 w-2 rounded-full"
                style={{ backgroundColor: color }}
              />
              {spot.label}
            </div>
            <div className="mt-0.5 flex items-center gap-2 font-mono text-[10px] text-slate-400">
              <span>{spot.zone}</span>
              <span className="uppercase">{spot.side}</span>
              {hasTarget && summary && (
                <span style={{ color }}>
                  {summary.valid
                    ? `${summary.solution_count} arc${summary.solution_count > 1 ? "s" : ""} · ${summary.min_bounces}B`
                    : "BLOCKED"}
                </span>
              )}
            </div>
          </div>
        </Html>
      )}
    </group>
  );
}

/** Clicked landing target pin with animated pulse ring and ability splash radius preview. */
function TargetMarker({
  position,
  normal,
  effectRadius,
  color,
}: {
  position: Vec3;
  normal: Vec3;
  effectRadius: number;
  color: string;
}) {
  const pulseRef = useRef<THREE.Mesh>(null);
  const quat = useMemo(() => {
    const q = new THREE.Quaternion();
    const n = new THREE.Vector3(normal[0], normal[1], normal[2]).normalize();
    q.setFromUnitVectors(new THREE.Vector3(0, 0, 1), n);
    return q;
  }, [normal]);

  useFrame(({ clock }) => {
    if (!pulseRef.current) return;
    const phase = (clock.getElapsedTime() * 1.1) % 1;
    const s = 0.5 + phase * 1.5;
    pulseRef.current.scale.set(s, s, 1);
    const mat = pulseRef.current.material as THREE.MeshBasicMaterial;
    mat.opacity = (1 - phase) * 0.65;
  });

  const isFloorish = normal[1] > 0.6;

  return (
    <group position={[position[0], position[1], position[2]]}>
      <group quaternion={quat} position={[normal[0] * 0.04, normal[1] * 0.04, normal[2] * 0.04]}>
        <mesh>
          <ringGeometry args={[0.18, 0.34, 24]} />
          <meshBasicMaterial color="#ff4655" side={THREE.DoubleSide} />
        </mesh>
        <mesh ref={pulseRef}>
          <ringGeometry args={[0.28, 0.36, 32]} />
          <meshBasicMaterial color="#ff4655" transparent opacity={0.6} side={THREE.DoubleSide} depthWrite={false} />
        </mesh>
        {isFloorish && effectRadius > 0.5 && (
          <>
            <mesh>
              <ringGeometry args={[effectRadius - 0.09, effectRadius, 48]} />
              <meshBasicMaterial color={color} transparent opacity={0.42} side={THREE.DoubleSide} depthWrite={false} />
            </mesh>
            <mesh>
              <circleGeometry args={[effectRadius, 48]} />
              <meshBasicMaterial color={color} transparent opacity={0.07} side={THREE.DoubleSide} depthWrite={false} />
            </mesh>
          </>
        )}
      </group>
      {/* Crisp vertical crosshair needle */}
      <mesh position={[0, 0.42, 0]}>
        <cylinderGeometry args={[0.025, 0.025, 0.84, 8]} />
        <meshBasicMaterial color="#ff4655" />
      </mesh>
      <mesh position={[0, 0.88, 0]}>
        <sphereGeometry args={[0.11, 12, 12]} />
        <meshBasicMaterial color="#ff4655" />
      </mesh>
    </group>
  );
}

/** Renders the active trajectory arc, animated glowing projectile, and numbered bounce markers. */
function ActiveTrajectory({
  solution,
  showProjectile,
  inAimView,
}: {
  solution: LineupSolution;
  showProjectile: boolean;
  inAimView: boolean;
}) {
  const orbRef = useRef<THREE.Mesh>(null);
  const color = bounceColor(solution.bounces);

  const pts = useMemo(
    () => solution.trajectory.map((p) => new THREE.Vector3(p[0], p[1], p[2])),
    [solution.trajectory]
  );

  // Precompute cumulative arc lengths for smooth constant-feel animation
  const cumLen = useMemo(() => {
    const arr = [0];
    for (let i = 1; i < pts.length; i++) {
      arr.push(arr[i - 1] + pts[i].distanceTo(pts[i - 1]));
    }
    return arr;
  }, [pts]);

  useFrame(({ clock }) => {
    if (!orbRef.current || pts.length < 2) return;
    const total = cumLen[cumLen.length - 1];
    if (total < 1e-4) return;
    const period = Math.max(solution.flight_time, 0.8) + 0.45;
    const localT = clock.getElapsedTime() % period;
    const frac = Math.min(localT / Math.max(solution.flight_time, 0.8), 1);
    const targetDist = frac * total;
    let i = 1;
    while (i < cumLen.length - 1 && cumLen[i] < targetDist) i++;
    const segLen = Math.max(cumLen[i] - cumLen[i - 1], 1e-5);
    const alpha = (targetDist - cumLen[i - 1]) / segLen;
    orbRef.current.position.lerpVectors(pts[i - 1], pts[i], alpha);
  });

  if (pts.length < 2) return null;

  return (
    <group>
      <Line
        points={pts}
        color={color}
        lineWidth={inAimView ? 2.0 : 3.2}
        transparent
        opacity={inAimView ? 0.55 : 0.96}
      />
      {showProjectile && (
        <mesh ref={orbRef}>
          <sphereGeometry args={[inAimView ? 0.1 : 0.18, 16, 16]} />
          <meshStandardMaterial
            color="#ffffff"
            emissive={color}
            emissiveIntensity={2.0}
            toneMapped={false}
          />
        </mesh>
      )}
      {solution.bounce_events.map((b, idx) => {
        const q = new THREE.Quaternion().setFromUnitVectors(
          new THREE.Vector3(0, 0, 1),
          new THREE.Vector3(b.normal[0], b.normal[1], b.normal[2]).normalize()
        );
        return (
          <group key={idx} position={[b.position[0], b.position[1], b.position[2]]}>
            <mesh quaternion={q} position={[b.normal[0] * 0.04, b.normal[1] * 0.04, b.normal[2] * 0.04]}>
              <ringGeometry args={[0.16, 0.34, 20]} />
              <meshBasicMaterial color="#fbbf24" side={THREE.DoubleSide} />
            </mesh>
            {!inAimView && (
              <Html center position={[0, 0.45, 0]} style={{ pointerEvents: "none" }}>
                <div className="rounded bg-amber-400/95 px-1.5 py-0.5 font-mono text-[9px] font-bold text-slate-950 shadow">
                  B{idx + 1}
                </div>
              </Html>
            )}
          </group>
        );
      })}
    </group>
  );
}

/** Handles Orbit, Top-Down, and exact 103° horizontal FOV First-Person Aim camera transitions. */
function CameraRig({
  cameraMode,
  activeSolution,
  yawDeltaDeg,
  pitchDeltaDeg,
}: {
  cameraMode: CameraMode;
  activeSolution: LineupSolution | null;
  yawDeltaDeg: number;
  pitchDeltaDeg: number;
}) {
  const { camera, size } = useThree();
  const controlsRef = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const prevMode = useRef<CameraMode>(cameraMode);
  const savedOrbit = useRef<{ pos: THREE.Vector3; target: THREE.Vector3 }>({
    pos: new THREE.Vector3(-24, 34, 38),
    target: new THREE.Vector3(0, 1.5, 2),
  });

  useEffect(() => {
    const cam = camera as THREE.PerspectiveCamera;
    if (prevMode.current === "orbit" && cameraMode !== "orbit" && controlsRef.current) {
      savedOrbit.current.pos.copy(cam.position);
      savedOrbit.current.target.copy(controlsRef.current.target);
    }

    if (cameraMode === "top-down") {
      cam.fov = 44;
      cam.position.set(0, 66, 0.05);
      cam.up.set(0, 1, 0);
      cam.lookAt(0, 0, 0);
      cam.updateProjectionMatrix();
      if (controlsRef.current) {
        controlsRef.current.target.set(0, 0, 0);
        controlsRef.current.update();
      }
    } else if (cameraMode === "orbit" && prevMode.current !== "orbit") {
      cam.fov = 48;
      cam.position.copy(savedOrbit.current.pos);
      cam.up.set(0, 1, 0);
      cam.updateProjectionMatrix();
      if (controlsRef.current) {
        controlsRef.current.target.copy(savedOrbit.current.target);
        controlsRef.current.update();
      }
    }

    prevMode.current = cameraMode;
  }, [cameraMode, camera]);

  useEffect(() => {
    if (cameraMode !== "aim" || !activeSolution) return;
    const cam = camera as THREE.PerspectiveCamera;
    const aspect = size.width / Math.max(size.height, 1);
    cam.fov = getValorantVerticalFov(aspect);
    cam.near = 0.08;
    cam.far = 350;

    const [ex, ey, ez] = activeSolution.eye_position;
    const dir = dirFromAnglesDeg(
      activeSolution.yaw_deg + yawDeltaDeg,
      activeSolution.pitch_deg + pitchDeltaDeg
    );
    cam.position.set(ex, ey, ez);
    cam.up.set(0, 1, 0);
    cam.lookAt(ex + dir[0] * 25, ey + dir[1] * 25, ez + dir[2] * 25);
    cam.updateProjectionMatrix();
  }, [cameraMode, activeSolution, yawDeltaDeg, pitchDeltaDeg, camera, size.width, size.height]);

  if (cameraMode === "aim") {
    return null;
  }

  return (
    <OrbitControls
      ref={controlsRef}
      makeDefault
      enableDamping
      dampingFactor={0.08}
      maxPolarAngle={cameraMode === "top-down" ? 0.12 : Math.PI * 0.485}
      minDistance={5}
      maxDistance={98}
      target={[0, 1.5, 2]}
    />
  );
}

export function Scene3D(props: Scene3DProps) {
  const {
    mapDetail,
    cameraMode,
    showEdges,
    showSkybox,
    showAllArcs,
    selectedTarget,
    selectedTargetNormal,
    selectedSpotId,
    hoveredSpotId,
    targetSummaries,
    spotSolutions,
    activeSolution,
    effectRadius,
    yawDeltaDeg,
    pitchDeltaDeg,
    simPreview,
    onSurfaceClick,
    onSpotClick,
    onSpotHover,
    adminPlacementMode = false,
  } = props;

  // Load bundled .glb from GitHub Pages / static CDN first so a Pi 5 backend only serves tiny JSON requests;
  // automatically falls back to the solver server for newly uploaded dynamic maps.
  const primaryUrl = publicAssetUrl(`/maps/${mapDetail.map.slug}/visual.glb`);
  const fallbackUrl = resolveAssetUrl(mapDetail.map.visual_glb_url);

  const summaryBySpot = useMemo(() => {
    const m = new Map<string, SpotSolveSummary>();
    for (const s of targetSummaries) {
      m.set(s.standing_spot_id, s);
    }
    return m;
  }, [targetSummaries]);

  const ghostSolutions = useMemo(() => {
    if (cameraMode === "aim") return [];
    const list: LineupSolution[] = [];
    if (showAllArcs) {
      for (const s of targetSummaries) {
        if (s.valid && s.best_solution && s.best_solution.id !== activeSolution?.id) {
          list.push(s.best_solution);
        }
      }
    } else {
      for (const s of spotSolutions) {
        if (s.id !== activeSolution?.id) {
          list.push(s);
        }
      }
    }
    return list;
  }, [showAllArcs, targetSummaries, spotSolutions, activeSolution, cameraMode]);

  return (
    <div className={`relative h-full w-full ${adminPlacementMode ? "cursor-crosshair" : ""}`}>
      <Canvas
        shadows="percentage"
        dpr={[1, 2]}
        camera={{ position: [-24, 34, 38], fov: 48, near: 0.1, far: 360 }}
        gl={{ antialias: true, toneMapping: THREE.ACESFilmicToneMapping, toneMappingExposure: 1.08 }}
      >
        <SkyDome />
        <fog attach="fog" args={["#162436", 75, 195]} />

        {/* Stylized bright-courtyard three-point low-poly lighting */}
        <hemisphereLight args={["#c7dcf5", "#1c222d", 0.95]} />
        <directionalLight
          position={[32, 52, 26]}
          intensity={1.55}
          color="#fff4e4"
          castShadow
          shadow-mapSize={[2048, 2048]}
          shadow-camera-left={-38}
          shadow-camera-right={38}
          shadow-camera-top={38}
          shadow-camera-bottom={-38}
          shadow-camera-near={10}
          shadow-camera-far={130}
          shadow-bias={-0.0004}
        />
        <directionalLight position={[-30, 22, -24]} intensity={0.45} color="#7ab4f5" />

        {/* Subtle tactical horizon grid below map base */}
        <gridHelper args={[120, 30, "#1e293b", "#131c28"]} position={[0, -0.52, 0]} />

        <Suspense fallback={null}>
          <GlbErrorBoundary
            fallbackUrl={fallbackUrl}
            renderFallback={(fb) => (
              <MapModel
                url={fb}
                showEdges={showEdges}
                interactive={cameraMode !== "aim"}
                onSurfaceClick={onSurfaceClick}
              />
            )}
          >
            <MapModel
              url={primaryUrl}
              showEdges={showEdges}
              interactive={cameraMode !== "aim"}
              onSurfaceClick={onSurfaceClick}
            />
          </GlbErrorBoundary>
        </Suspense>

        {showSkybox && (
          <SkyboxBoundsOverlay
            min={mapDetail.map.bounds.min}
            max={mapDetail.map.bounds.max}
          />
        )}

        {/* Forced standing anchor spots */}
        {mapDetail.standing_spots.map((spot) => (
          <StandingSpotMarker
            key={spot.id}
            spot={spot}
            summary={summaryBySpot.get(spot.id)}
            hasTarget={Boolean(selectedTarget) && targetSummaries.length > 0}
            isSelected={spot.id === selectedSpotId}
            isHovered={spot.id === hoveredSpotId}
            hiddenInAim={cameraMode === "aim" && spot.id === selectedSpotId}
            onClick={() => onSpotClick(spot.id)}
            onHover={(h) => onSpotHover(h ? spot.id : null)}
          />
        ))}

        {/* Clicked landing target */}
        {selectedTarget && (
          <TargetMarker
            position={selectedTarget}
            normal={selectedTargetNormal || [0, 1, 0]}
            effectRadius={effectRadius}
            color={activeSolution ? bounceColor(activeSolution.bounces) : "#ff4655"}
          />
        )}

        {/* Secondary translucent trajectories */}
        {ghostSolutions.map((sol) => (
          <Line
            key={sol.id}
            points={sol.trajectory}
            color={bounceColor(sol.bounces)}
            lineWidth={1.35}
            transparent
            opacity={0.22}
          />
        ))}

        {/* Active selected lineup arc */}
        {activeSolution && (
          <ActiveTrajectory
            solution={activeSolution}
            showProjectile={true}
            inAimView={cameraMode === "aim"}
          />
        )}

        {/* Micro-adjust forward simulation ghost arc */}
        {simPreview && simPreview.trajectory.length >= 2 && (
          <group>
            <Line
              points={simPreview.trajectory}
              color={simPreview.hit_skybox ? "#ef4444" : "#facc15"}
              lineWidth={2.2}
              dashed
              dashSize={0.55}
              gapSize={0.3}
            />
            <mesh position={simPreview.landing_position}>
              <sphereGeometry args={[0.16, 12, 12]} />
              <meshBasicMaterial color={simPreview.hit_skybox ? "#ef4444" : "#facc15"} />
            </mesh>
          </group>
        )}

        <CameraRig
          cameraMode={cameraMode}
          activeSolution={activeSolution}
          yawDeltaDeg={yawDeltaDeg}
          pitchDeltaDeg={pitchDeltaDeg}
        />
      </Canvas>
    </div>
  );
}
