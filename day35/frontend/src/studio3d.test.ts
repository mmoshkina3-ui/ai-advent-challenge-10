import { describe, expect, it } from "vitest";
import { beamGeometry } from "./studio3d.js";

describe("объёмный луч", () => {
  it("конус растёт от головы прибора вдоль +Z", () => {
    const geometry = beamGeometry();
    geometry.computeBoundingBox();
    const box = geometry.boundingBox;
    expect(box).not.toBeNull();
    expect(box?.min.z).toBe(0);
    expect(box?.max.z).toBeGreaterThan(0);
    geometry.dispose();
  });
});
