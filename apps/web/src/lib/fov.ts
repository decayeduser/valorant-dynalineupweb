import type { Vec3 } from "@dvalolineup/api-types";

/** Valorant's native horizontal FOV on 16:9 displays (degrees). */
export const VALORANT_HFOV_16_9_DEG = 103.0;

/**
 * Valorant locks vertical FOV to the 16:9 equivalent of 103° horizontal FOV:
 *   vfov = 2 * atan(tan(103° / 2) / (16 / 9)) ≈ 70.5328°
 */
export const VALORANT_VFOV_DEG =
  (2 * Math.atan(Math.tan(((VALORANT_HFOV_16_9_DEG / 2) * Math.PI) / 180) / (16 / 9)) * 180) /
  Math.PI;

/**
 * Returns the vertical FOV for Three.js PerspectiveCamera.
 * Matches Valorant's locked vertical FOV (Hor+ on ultrawide, exact 103° HFOV at 16:9).
 */
export function getValorantVerticalFov(aspect?: number): number {
  if (aspect && aspect < 16 / 9) {
    // On narrow viewports, preserve vertical clarity while keeping horizontal FOV comfortable
    const clamped = Math.max(aspect, 1.0);
    const vfov =
      (2 *
        Math.atan(Math.tan(((VALORANT_HFOV_16_9_DEG / 2) * Math.PI) / 180) / clamped) *
        180) /
      Math.PI;
    return Math.min(vfov, 88);
  }
  return VALORANT_VFOV_DEG;
}

/**
 * Canonical right-handed Y-up direction vector matching apps/solver/src/physics/math.rs:
 *   yaw = 0°   -> (0, 0, -1) (North / -Z)
 *   yaw = 90°  -> (+1, 0, 0) (East / +X)
 *   pitch > 0° -> looking up (+Y)
 */
export function dirFromAnglesDeg(yawDeg: number, pitchDeg: number): Vec3 {
  const yaw = (yawDeg * Math.PI) / 180;
  const clampedPitch = Math.max(-89.5, Math.min(89.5, pitchDeg));
  const pitch = (clampedPitch * Math.PI) / 180;
  const cp = Math.cos(pitch);
  return [cp * Math.sin(yaw), Math.sin(pitch), -cp * Math.cos(yaw)];
}

export function normalizeYawDeg(yawDeg: number): number {
  let y = yawDeg % 360;
  if (y < 0) y += 360;
  return y;
}

export function compassLabel(yawDeg: number): string {
  const dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"];
  const idx = Math.round(normalizeYawDeg(yawDeg) / 45) % 8;
  return dirs[idx];
}

export function bounceColor(bounces: number): string {
  if (bounces === 0) return "#38bdf8"; // Direct cyan
  if (bounces === 1) return "#818cf8"; // 1-bounce indigo
  return "#fbbf24"; // 2-bounce amber
}
