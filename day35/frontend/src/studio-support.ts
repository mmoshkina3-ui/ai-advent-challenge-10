export type SubjectKind = "ceramics" | "portrait" | "product";

export interface SubjectHint {
  title: string;
  idea: string;
  location: string;
  people: number;
  shots: { title: string }[];
}

export const STUDIO_HALF = 3.3;

let webglCache: boolean | null = null;

export function webglAvailable(): boolean {
  if (webglCache !== null) return webglCache;
  webglCache = detectWebgl();
  return webglCache;
}

export function subjectKindFromBrief(brief: SubjectHint | null): SubjectKind {
  if (!brief) return "portrait";
  const text = [brief.title, brief.idea, brief.location, ...brief.shots.map((shot) => shot.title)]
    .join(" ")
    .toLowerCase()
    .replace(/ё/g, "е");
  if (/глин|керам|гончар|ваз/.test(text)) return "ceramics";
  if (brief.people === 0 || /предмет|флакон|продукт|натюр|чашк|бутыл/.test(text)) return "product";
  return "portrait";
}

export function planToWorld(x: number, y: number): { x: number; z: number } {
  return {
    x: ((clamp(x, 0, 100) - 50) / 50) * STUDIO_HALF,
    z: ((clamp(y, 0, 100) - 50) / 50) * STUDIO_HALF,
  };
}

export function worldToPlan(x: number, z: number): { x: number; y: number } {
  return {
    x: round1(clamp(50 + (x / STUDIO_HALF) * 50, 2, 98)),
    y: round1(clamp(50 + (z / STUDIO_HALF) * 50, 2, 98)),
  };
}

export function powerToPercent(power: string): number {
  const text = power.toLowerCase().replace(/ё/g, "е");
  const percent = text.match(/(\d+(?:[.,]\d+)?)\s*%/);
  if (percent) return clamp(Number(percent[1]?.replace(",", ".")), 0, 200);
  if (text.includes("1/16")) return 18;
  if (text.includes("1/8")) return 28;
  if (text.includes("1/4")) return 46;
  if (text.includes("1/2")) return 72;
  if (text.includes("солн")) return 130;
  if (text.includes("пассив")) return 34;
  if (text.includes("днев")) return 90;
  if (text.includes("ламп")) return 55;
  return 70;
}

function detectWebgl(): boolean {
  if (typeof document === "undefined") return false;
  try {
    const canvas = document.createElement("canvas");
    const gl = canvas.getContext("webgl2") || canvas.getContext("webgl");
    if (!gl) return false;
    const version = gl.getParameter(gl.VERSION);
    return typeof version === "string" && /webgl/i.test(version);
  } catch {
    return false;
  }
}

function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, value));
}

function round1(value: number): number {
  return Math.round(value * 10) / 10;
}
