/**
 * The camera's numbers (lighting-and-backdrops.md §3), as the editor reads and writes them. The
 * framing itself (where the camera goes so the subject lands at x, y with `height`, and how a
 * placed object is moved onto its spot) runs in the scene renderer, `xds/blender/framing.py`:
 * Blender is the only thing that draws 3D, so it is the only thing that frames it.
 */
import type { FrameCamera, FreeCamera, Vec3 } from "@xds/protocol";
import { DEG2RAD, RAD2DEG } from "./pose";

export const FRAME_DEFAULTS = { x: 50, y: 55, height: 55, yaw: 25, pitch: 12, fov: 30 } as const;

export type ResolvedFrame = { mode: "frame"; x: number; y: number; height: number; yaw: number; pitch: number; fov: number };
export type ResolvedCamera = ResolvedFrame | FreeCamera;

export function resolveCamera(camera?: FrameCamera | FreeCamera | null): ResolvedCamera {
  if (camera && camera.mode === "free") return camera;
  const c = (camera ?? {}) as FrameCamera;
  return {
    mode: "frame",
    x: c.x ?? FRAME_DEFAULTS.x,
    y: c.y ?? FRAME_DEFAULTS.y,
    height: c.height ?? FRAME_DEFAULTS.height,
    yaw: c.yaw ?? FRAME_DEFAULTS.yaw,
    pitch: c.pitch ?? FRAME_DEFAULTS.pitch,
    fov: c.fov ?? FRAME_DEFAULTS.fov,
  };
}

const MAX_PITCH = 89;

/** Unit vector from the subject toward the camera. yaw 0/pitch 0 looks from +Z; +yaw is from the right (+X), +pitch from above. */
export function yawPitchToDirection(yaw: number, pitch: number): Vec3 {
  const p = Math.max(-MAX_PITCH, Math.min(MAX_PITCH, pitch)) * DEG2RAD;
  const y = yaw * DEG2RAD;
  return [Math.sin(y) * Math.cos(p), Math.sin(p), Math.cos(y) * Math.cos(p)];
}

/** Inverse of `yawPitchToDirection` (degrees). */
export function directionToYawPitch(dir: Vec3): { yaw: number; pitch: number } {
  const l = Math.hypot(dir[0], dir[1], dir[2]) || 1;
  const [x, y, z] = [dir[0] / l, dir[1] / l, dir[2] / l];
  return { yaw: Math.atan2(x, z) * RAD2DEG, pitch: Math.asin(Math.max(-1, Math.min(1, y))) * RAD2DEG };
}
