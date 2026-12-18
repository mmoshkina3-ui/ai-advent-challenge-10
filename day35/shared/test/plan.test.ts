import { describe, expect, it } from "vitest";
import { fallbackShootPlan, kelvinToRgb, parseShootPlan, progressText } from "../src/index.js";
import type { Brief, LightPreset } from "../src/index.js";

const brief: Brief = {
  id: "b-keramika",
  title: "Керамистка на рассвете",
  idea: "Портрет керамистки в мастерской, руки в глине",
  mood: "тёплый",
  people: 1,
  lighting: "боковой свет из окна",
  location: "мастерская",
  status: "ready",
  shots: [
    { title: "Руки в глине", framing: "крупный план" },
    { title: "Лицо у окна", framing: "поясной портрет" },
  ],
};

const presets: LightPreset[] = ["original", "golden_hour", "cool_daylight", "dramatic_studio"];

describe("режиссёрский план", () => {
  it("резервный план проходит схему и считает тайминг", () => {
    for (const preset of presets) {
      const plan = fallbackShootPlan(brief, preset);
      expect(parseShootPlan(plan)).toEqual(plan);
      expect(plan.degraded).toBe(true);
      expect(plan.timeline[0]?.kind).toBe("prep");
      expect(plan.timeline.some((block) => block.kind === "relight")).toBe(true);
      expect(plan.storyboard.every((shot) => shot.done === false)).toBe(true);
    }
  });

  it("золотой час теплее холодного дня", () => {
    const warm = fallbackShootPlan(brief, "golden_hour");
    const cool = fallbackShootPlan(brief, "cool_daylight");
    const warmMax = Math.max(...warm.lightingSetup.sources.map((source) => source.kelvin));
    const coolMin = Math.min(...cool.lightingSetup.sources.map((source) => source.kelvin));
    expect(warmMax).toBeLessThan(coolMin);
    expect(warm.camera.whiteBalanceK).toBeLessThan(cool.camera.whiteBalanceK);
    expect(warm.camera.aperture).toBe("f/1.8");
  });

  it("3200K рисуется теплее, чем 6500K", () => {
    const amber = kelvinToRgb(3200);
    const blue = kelvinToRgb(6500);
    expect(amber.r).toBeGreaterThan(amber.b);
    expect(blue.b).toBeGreaterThan(blue.r);
  });

  it("битый JSON не становится планом", () => {
    expect(parseShootPlan(null)).toBeNull();
    expect(parseShootPlan({ camera: {} })).toBeNull();
    const plan = fallbackShootPlan(brief, "original");
    plan.lightingSetup.sources[0]!.kelvin = 99999;
    expect(parseShootPlan(plan)).toBeNull();
  });

  it("прогресс считает неснтые минуты", () => {
    const plan = fallbackShootPlan(brief, "original");
    plan.storyboard[0]!.done = true;
    const left = plan.storyboard.slice(1).reduce((sum, shot) => sum + shot.durationMin, 0);
    expect(progressText(plan)).toBe(`Снято 1 из ${plan.storyboard.length} · осталось ${left} мин`);
  });
});
