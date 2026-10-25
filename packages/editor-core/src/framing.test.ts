import { describe, expect, it } from "vitest";
import { directionToYawPitch, resolveCamera, yawPitchToDirection } from "./framing";
import { resolvePlace } from "./place";

describe("framing numbers", () => {
  it("fills defaults", () => {
    expect(resolveCamera()).toEqual({ mode: "frame", x: 50, y: 55, height: 55, yaw: 25, pitch: 12, fov: 30 });
    expect(resolveCamera({ mode: "free", position: [0, 1, 5], target: [0, 0, 0], fov: 40 }).mode).toBe("free");
    expect(resolvePlace({ x: 30 })).toEqual({ x: 30, y: 55, height: 40 });
  });

  it("converts yaw/pitch to a direction and back", () => {
    expect(yawPitchToDirection(0, 0)).toEqual([0, 0, 1]);
    const d = yawPitchToDirection(90, 0);
    expect(d[0]).toBeCloseTo(1);
    const yp = directionToYawPitch(yawPitchToDirection(25, 12));
    expect(yp.yaw).toBeCloseTo(25);
    expect(yp.pitch).toBeCloseTo(12);
    expect(directionToYawPitch([0, 0, 5]).yaw).toBeCloseTo(0); // not normalized: still a direction
  });
});
