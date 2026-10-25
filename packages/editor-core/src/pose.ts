/**
 * Pose numbers. A `Pose` is position (m), rotation (Euler degrees, XYZ order, as in three.js and
 * glTF tools) and scale; the scene renderer turns it into Blender's space. The editor resolves a
 * node's pose over its object's and edits angles.
 */
import type { Pose, Vec3 } from "@xds/protocol";

export interface ResolvedPose {
  position: Vec3;
  rotation: Vec3; // degrees
  scale: Vec3;
}

export const DEG2RAD = Math.PI / 180;
export const RAD2DEG = 180 / Math.PI;

export const IDENTITY_POSE: ResolvedPose = {
  position: [0, 0, 0],
  rotation: [0, 0, 0],
  scale: [1, 1, 1],
};

/** Node pose overrides the catalog pose field by field; missing fields use the identity. */
export function resolvePose(catalog?: Pose | null, override?: Pose | null): ResolvedPose {
  return {
    position: [...(override?.position ?? catalog?.position ?? IDENTITY_POSE.position)] as Vec3,
    rotation: [...(override?.rotation ?? catalog?.rotation ?? IDENTITY_POSE.rotation)] as Vec3,
    scale: [...(override?.scale ?? catalog?.scale ?? IDENTITY_POSE.scale)] as Vec3,
  };
}

/** Normalize an angle in degrees to (-180, 180]. */
export function wrapDegrees(d: number): number {
  let r = ((d + 180) % 360 + 360) % 360 - 180;
  if (r === -180) r = 180;
  return r;
}
