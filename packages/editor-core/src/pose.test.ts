import { describe, expect, it } from "vitest";
import { resolvePose, wrapDegrees } from "./pose";

describe("pose", () => {
  it("resolves node pose over catalog pose field by field", () => {
    const p = resolvePose({ position: [1, 2, 3], rotation: [0, 90, 0], scale: [2, 2, 2] }, { position: [0, 0, 1] });
    expect(p).toEqual({ position: [0, 0, 1], rotation: [0, 90, 0], scale: [2, 2, 2] });
    expect(resolvePose()).toEqual({ position: [0, 0, 0], rotation: [0, 0, 0], scale: [1, 1, 1] });
  });

  it("wraps angles", () => {
    expect(wrapDegrees(190)).toBe(-170);
    expect(wrapDegrees(-180)).toBe(180);
    expect(wrapDegrees(540)).toBe(180);
  });
});
