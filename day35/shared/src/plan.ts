import type {
  Brief,
  CallSheet,
  CameraSetup,
  FramingKind,
  LightPreset,
  LightRole,
  LightSource,
  ShootPlan,
  StoryboardShot,
  TimelineBlock,
} from "./types.js";

export const LIGHT_PRESETS: LightPreset[] = ["original", "golden_hour", "cool_daylight", "dramatic_studio"];

export const PRESET_LABELS: Record<LightPreset, string> = {
  original: "Оригинал брифа",
  golden_hour: "Золотой час",
  cool_daylight: "Холодный день",
  dramatic_studio: "Контрастная студия",
};

export const ROLE_LABELS: Record<LightRole, string> = {
  key: "Рисующий",
  fill: "Заполняющий",
  rim: "Контровой",
  window: "Окно",
  practical: "Практический",
};

export const FRAMING_LABELS: Record<FramingKind, string> = {
  closeup: "Крупный",
  medium: "Средний",
  wide: "Общий",
  detail: "Деталь",
};

const ROLES: LightRole[] = ["key", "fill", "rim", "window", "practical"];
const FRAMINGS: FramingKind[] = ["closeup", "medium", "wide", "detail"];
const LENS: Record<FramingKind, number> = { closeup: 85, medium: 50, wide: 35, detail: 90 };
const DURATION: Record<FramingKind, number> = { closeup: 10, medium: 12, wide: 14, detail: 8 };
const ANGLES: Record<FramingKind, string> = {
  closeup: "чуть выше глаз",
  medium: "уровень глаз",
  wide: "уровень глаз, шаг назад",
  detail: "почти сверху, не плоский каталог",
};
const NOTES: Record<FramingKind, string> = {
  closeup: "Рисующий чуть выше, тень на дальней щеке мягкая",
  medium: "Заполняющий ближе к лицу, место ещё читается",
  wide: "Общий свет, источник виден в кадре",
  detail: "Боковой свет, блик длинный и спокойный",
};

const KELVIN: Record<LightPreset, Record<LightRole, number>> = {
  original: { key: 5200, fill: 4800, rim: 4500, window: 5200, practical: 3200 },
  golden_hour: { key: 3400, fill: 3800, rim: 2900, window: 3400, practical: 3200 },
  cool_daylight: { key: 6200, fill: 6500, rim: 5600, window: 6400, practical: 5000 },
  dramatic_studio: { key: 4800, fill: 4500, rim: 3200, window: 5000, practical: 3200 },
};

interface Spot {
  x: number;
  y: number;
  distanceM: number;
}

interface Layout {
  subject: { x: number; y: number };
  camera: { x: number; y: number };
  spots: Record<LightRole, Spot>;
}

const LAYOUT: Record<LightPreset, Layout> = {
  original: {
    subject: { x: 50, y: 50 },
    camera: { x: 50, y: 82 },
    spots: {
      key: { x: 30, y: 40, distanceM: 1.6 },
      fill: { x: 76, y: 48, distanceM: 1.3 },
      rim: { x: 66, y: 22, distanceM: 2 },
      window: { x: 14, y: 28, distanceM: 1.8 },
      practical: { x: 78, y: 24, distanceM: 2.2 },
    },
  },
  golden_hour: {
    subject: { x: 48, y: 46 },
    camera: { x: 52, y: 80 },
    spots: {
      key: { x: 16, y: 68, distanceM: 6 },
      fill: { x: 80, y: 58, distanceM: 1.1 },
      rim: { x: 64, y: 18, distanceM: 5 },
      window: { x: 18, y: 62, distanceM: 4 },
      practical: { x: 82, y: 30, distanceM: 2 },
    },
  },
  cool_daylight: {
    subject: { x: 46, y: 48 },
    camera: { x: 50, y: 82 },
    spots: {
      key: { x: 22, y: 30, distanceM: 2.4 },
      fill: { x: 74, y: 40, distanceM: 1.4 },
      rim: { x: 70, y: 18, distanceM: 2.4 },
      window: { x: 12, y: 24, distanceM: 2.2 },
      practical: { x: 84, y: 36, distanceM: 2 },
    },
  },
  dramatic_studio: {
    subject: { x: 50, y: 48 },
    camera: { x: 50, y: 84 },
    spots: {
      key: { x: 26, y: 36, distanceM: 1.6 },
      fill: { x: 78, y: 50, distanceM: 1.4 },
      rim: { x: 62, y: 16, distanceM: 2.2 },
      window: { x: 12, y: 20, distanceM: 2.5 },
      practical: { x: 84, y: 22, distanceM: 2.1 },
    },
  },
};

export function isLightPreset(value: unknown): value is LightPreset {
  return typeof value === "string" && (LIGHT_PRESETS as string[]).includes(value);
}

export function kelvinToRgb(kelvin: number): { r: number; g: number; b: number } {
  const k = clamp(Number.isFinite(kelvin) ? kelvin : 5200, 2000, 9000);
  const t = (k - 2700) / (6500 - 2700);
  const warm = { r: 255, g: 166, b: 64 };
  const mid = { r: 255, g: 228, b: 196 };
  const cool = { r: 166, g: 204, b: 255 };
  if (t <= 0) return mix(warm, { r: 255, g: 120, b: 36 }, clamp(-t, 0, 1));
  if (t >= 1) return mix(cool, { r: 132, g: 176, b: 255 }, clamp(t - 1, 0, 1));
  if (t < 0.45) return mix(warm, mid, t / 0.45);
  return mix(mid, cool, (t - 0.45) / 0.55);
}

export function kelvinCss(kelvin: number): string {
  const { r, g, b } = kelvinToRgb(kelvin);
  return `rgb(${r}, ${g}, ${b})`;
}

export function horizontalFovDeg(focalLengthMm: number): number {
  const focal = Math.max(14, focalLengthMm);
  return Math.round(((2 * Math.atan(18 / focal) * 180) / Math.PI) * 10) / 10;
}

export function bearingDeg(from: { x: number; y: number }, to: { x: number; y: number }): number {
  const deg = (Math.atan2(to.y - from.y, to.x - from.x) * 180) / Math.PI;
  return Math.round((deg + 360) % 360);
}

export function cameraChip(camera: CameraSetup): string {
  return `${camera.focalLengthMm}mm · ${camera.aperture} · ${camera.shutter} · ISO ${camera.iso} · ${camera.whiteBalanceK}K`;
}

export function progressText(plan: ShootPlan): string {
  const total = plan.storyboard.length;
  const done = plan.storyboard.filter((shot) => shot.done).length;
  const left = plan.storyboard.filter((shot) => !shot.done).reduce((sum, shot) => sum + shot.durationMin, 0);
  return `Снято ${done} из ${total} · осталось ${left} мин`;
}

export function buildTimeline(shots: StoryboardShot[]): TimelineBlock[] {
  const ordered = [...shots].sort((a, b) => a.order - b.order);
  const blocks: TimelineBlock[] = [{ id: "prep", startMin: 0, endMin: 8, label: "Подготовка камеры и света", kind: "prep" }];
  let cursor = 8;
  let previous = "";
  for (const shot of ordered) {
    const note = shot.lightingNote.trim();
    if (previous && note !== previous) {
      const end = cursor + 4;
      blocks.push({
        id: `relight-${shot.id}`,
        startMin: cursor,
        endMin: end,
        label: "Смена света",
        kind: "relight",
        shotId: shot.id,
      });
      cursor = end;
    }
    const end = cursor + shot.durationMin;
    blocks.push({
      id: `take-${shot.id}`,
      startMin: cursor,
      endMin: end,
      label: shot.title,
      kind: "shot",
      shotId: shot.id,
    });
    cursor = end;
    previous = note;
  }
  return blocks;
}

export function fallbackShootPlan(brief: Brief, preset: LightPreset = "original", reason = "Модель недоступна", now = new Date()): ShootPlan {
  const storyboard = storyboardFor(brief);
  const plan: ShootPlan = {
    briefId: brief.id,
    preset,
    degraded: true,
    degradedReason: clip(reason, 280) || "Модель недоступна",
    generatedAt: now.toISOString(),
    camera: cameraFor(brief, preset, storyboard),
    lightingSetup: lightingFor(brief, preset),
    storyboard,
    timeline: [],
    callSheet: callSheetFor(brief, preset, storyboard),
  };
  plan.timeline = buildTimeline(plan.storyboard);
  return plan;
}

export function parseShootPlan(value: unknown): ShootPlan | null {
  const body = asObject(value);
  if (!body) return null;
  if (typeof body.briefId !== "string" || !body.briefId.trim() || body.briefId.trim().length > 80) return null;
  if (!isLightPreset(body.preset)) return null;
  if (typeof body.degraded !== "boolean") return null;
  if (body.degradedReason !== undefined && !text(body.degradedReason, 1, 300)) return null;
  if (typeof body.generatedAt !== "string" || !/^\d{4}-\d{2}-\d{2}T/.test(body.generatedAt)) return null;
  const camera = parseCamera(body.camera);
  const lightingSetup = parseLighting(body.lightingSetup);
  const storyboard = parseStoryboard(body.storyboard);
  const timeline = parseTimeline(body.timeline);
  const callSheet = parseCallSheet(body.callSheet);
  if (!camera || !lightingSetup || !storyboard || !timeline || !callSheet) return null;
  const plan: ShootPlan = {
    briefId: body.briefId.trim(),
    preset: body.preset,
    degraded: body.degraded,
    generatedAt: body.generatedAt,
    camera,
    lightingSetup,
    storyboard,
    timeline,
    callSheet,
  };
  if (typeof body.degradedReason === "string") plan.degradedReason = body.degradedReason.trim();
  return plan;
}

function storyboardFor(brief: Brief): StoryboardShot[] {
  const mapped = brief.shots.map((shot) => seedShot(shot.title, framingFromText(shot.framing), brief));
  const frames = new Set(mapped.map((shot) => shot.framing));
  const shots = [];
  if (!frames.has("wide")) shots.push(seedShot(brief.location ? `${capitalize(brief.location)} целиком` : "Место целиком", "wide", brief));
  shots.push(...mapped);
  if (!frames.has("detail") && shots.length < 6) shots.push(seedShot(detailTitle(brief), "detail", brief));
  if (!frames.has("closeup") && brief.people > 0 && shots.length < 6) {
    shots.push(seedShot("Лицо крупно", "closeup", brief));
  }
  return shots.slice(0, 6).map((shot, index) => ({
    ...shot,
    id: `shot-${index + 1}`,
    order: index + 1,
    done: false,
  }));
}

function seedShot(title: string, framing: FramingKind, brief: Brief): Omit<StoryboardShot, "id" | "order" | "done"> {
  return {
    title: clip(title, 80),
    framing,
    lensMm: LENS[framing],
    angle: ANGLES[framing],
    poseCue: poseFor(framing, brief, title),
    lightingNote: NOTES[framing],
    durationMin: DURATION[framing],
  };
}

function lightingFor(brief: Brief, preset: LightPreset): ShootPlan["lightingSetup"] {
  const layout = LAYOUT[preset];
  const roles = rolesFor(brief, preset);
  const subject = { x: layout.subject.x, y: layout.subject.y, facingDeg: 0 };
  const cameraPos = { x: layout.camera.x, y: layout.camera.y };
  subject.facingDeg = bearingDeg(subject, cameraPos);
  const sources = roles.map((role) => sourceFor(role, preset, brief, layout, subject));
  return { sources, subject, cameraPos };
}

function sourceFor(role: LightRole, preset: LightPreset, brief: Brief, layout: Layout, subject: { x: number; y: number }): LightSource {
  const spot = layout.spots[role];
  return {
    id: role,
    role,
    label: ROLE_LABELS[role],
    x: spot.x,
    y: spot.y,
    angleDeg: bearingDeg(spot, subject),
    kelvin: kelvinFor(role, preset, brief),
    modifier: modifierFor(role, preset, brief),
    power: powerFor(role, preset),
    distanceM: spot.distanceM,
    tip: tipFor(role, preset, brief),
  };
}

function rolesFor(brief: Brief, preset: LightPreset): LightRole[] {
  if (preset === "dramatic_studio") return ["key", "fill", "rim"];
  if (preset === "golden_hour") return ["key", "fill", "rim"];
  if (preset === "cool_daylight") return ["window", "fill", "rim"];
  const text = norm(`${brief.lighting} ${brief.location} ${brief.mood} ${brief.idea}`);
  if (/софтбокс|студ/.test(text)) return ["key", "fill", "rim"];
  if (/витрин|ламп/.test(text)) return ["practical", "fill", "rim"];
  if (/окн|мастер|рассвет/.test(text)) return ["window", "fill", "key"];
  return ["key", "fill"];
}

function kelvinFor(role: LightRole, preset: LightPreset, brief: Brief): number {
  if (preset === "original" && role === "practical") {
    const warm = /ламп|витрин|тепл/.test(norm(`${brief.lighting} ${brief.mood}`));
    return warm ? 3200 : KELVIN.original.practical;
  }
  return KELVIN[preset][role];
}

function modifierFor(role: LightRole, preset: LightPreset, brief: Brief): string {
  if (preset === "golden_hour") {
    if (role === "key") return "без насадки, низкое солнце";
    if (role === "fill") return "золотой отражатель";
    return "край солнца сзади";
  }
  if (preset === "cool_daylight") {
    if (role === "window" || role === "key") return "открытое небо, большой источник";
    if (role === "fill") return "серебряный отражатель";
    return "слабый холодный контровой";
  }
  if (preset === "dramatic_studio") {
    if (role === "key") return "рефлектор, жёсткий край";
    if (role === "fill") return "софтбокс 60 см, слабо";
    return "соты, узкий луч";
  }
  if (role === "window") return /тюл|штор/.test(norm(brief.lighting)) ? "окно и штора" : "окно, лёгкий тюль";
  if (role === "practical") return /витрин/.test(norm(brief.lighting)) ? "свет витрины" : "тёплая лампа";
  if (role === "key" && /софтбокс/.test(norm(brief.lighting))) return "софтбокс сбоку";
  if (role === "key" && /окн/.test(norm(brief.lighting))) return "свет от окна";
  if (role === "rim") return "узкий контровой";
  return "белый отражатель";
}

function powerFor(role: LightRole, preset: LightPreset): string {
  if (preset === "golden_hour" && (role === "key" || role === "rim")) return "солнце";
  if (preset === "dramatic_studio" && role === "key") return "1/2";
  if (preset === "dramatic_studio" && role === "fill") return "1/8";
  if (preset === "dramatic_studio" && role === "rim") return "1/4";
  if (role === "window") return "дневной";
  if (role === "practical") return "лампа";
  if (role === "fill") return "пассивный";
  return "1/2";
}

function tipFor(role: LightRole, preset: LightPreset, brief: Brief): string {
  const place = brief.location ? ` В месте «${clip(brief.location, 40)}» не перекрывайте этот источник.` : "";
  if (preset === "golden_hour" && role === "key") return `Держите солнце сбоку и низко, чтобы свет скользил, а не бил в глаза.${place}`;
  if (preset === "cool_daylight" && (role === "window" || role === "key")) return `Большой холодный источник сбоку. Человек боком к нему, не лицом.${place}`;
  if (preset === "dramatic_studio" && role === "key") return "Жёсткий рисующий с одной стороны. Тень на дальней щеке глубокая, но глаз ещё виден.";
  if (role === "fill") return "Заполняющий только поднимает тень. Если он ярче рисующего, объём пропадёт.";
  if (role === "rim") return "Контровой отделяет фигуру от фона. Он не должен попасть в объектив бликом.";
  if (role === "window") return `Окно сбоку, не в лоб. Вспышку при окне не включайте.${place}`;
  return `Практический свет оставьте цветом места. Не перебивайте его вспышкой.${place}`;
}

function cameraFor(brief: Brief, preset: LightPreset, shots: StoryboardShot[]): CameraSetup {
  const portrait = shots.some((shot) => shot.framing === "closeup") || brief.people === 1;
  const focal = brief.people > 1 ? 35 : brief.people === 0 ? 90 : portrait ? 85 : 50;
  if (preset === "golden_hour") {
    return {
      focalLengthMm: brief.people > 1 ? 50 : focal,
      aperture: brief.people > 1 ? "f/2.8" : "f/1.8",
      shutter: "1/500s",
      iso: 200,
      whiteBalanceK: 4200,
      note: "Золотой час: тёплый баланс и короткая выдержка, чтобы жест не смазался.",
    };
  }
  if (preset === "cool_daylight") {
    return {
      focalLengthMm: brief.people > 1 ? 35 : brief.people === 0 ? 50 : 50,
      aperture: "f/2.8",
      shutter: "1/250s",
      iso: 200,
      whiteBalanceK: 6200,
      note: "Холодный день: баланс ближе к небу, диафрагма чуть закрыта, чтобы место читалось.",
    };
  }
  if (preset === "dramatic_studio") {
    return {
      focalLengthMm: brief.people === 0 ? 90 : 85,
      aperture: "f/4",
      shutter: "1/200s",
      iso: 100,
      whiteBalanceK: 4800,
      note: "Контрастная студия: низкая чувствительность, рисующий держит лицо, фон уходит в тень.",
    };
  }
  const warm = /тепл|рассвет|золот|ламп|витрин/.test(norm(`${brief.mood} ${brief.lighting} ${brief.title}`));
  return {
    focalLengthMm: focal,
    aperture: brief.people === 0 ? "f/8" : brief.people > 1 ? "f/2.8" : "f/1.8",
    shutter: brief.people === 0 ? "1/125s" : "1/250s",
    iso: 200,
    whiteBalanceK: warm ? 4800 : 5200,
    note: brief.lighting ? `По брифу: ${clip(brief.lighting, 160)}.` : "Базовые настройки, пока свет брифа не уточнён.",
  };
}

function callSheetFor(brief: Brief, preset: LightPreset, shots: StoryboardShot[]): CallSheet {
  const lenses = [...new Set(shots.map((shot) => `${shot.lensMm} мм`))];
  const checklist = [
    "Камера и запасная батарея",
    `Объективы: ${lenses.join(", ")}`,
    "Серая карта или белый лист",
    "Салфетка для оптики",
  ];
  const text = norm(`${brief.idea} ${brief.title} ${brief.location} ${brief.lighting}`);
  if (/глин/.test(text)) checklist.push("Глина и фартук, если они в кадре");
  if (/улиц|витрин/.test(text)) checklist.push("Съёмка с тротуара, следить за прохожими");
  if (/кухн|дом|стол|чаш/.test(text)) checklist.push("Вещи на столе оставить живыми");
  if (brief.people > 1) checklist.push("Вода для людей в кадре");
  if (brief.people === 0) checklist.push("Перчатки, чтобы не оставить следы");
  if (preset === "dramatic_studio") checklist.push("Стойки, рефлектор и соты");
  if (preset === "golden_hour") checklist.push("Золотой отражатель");
  return {
    checklist: checklist.slice(0, 8),
    backupPlan: backupFor(brief, preset),
    vkPromoCaption: vkFor(brief, preset),
  };
}

function backupFor(brief: Brief, preset: LightPreset): string {
  const text = norm(`${brief.lighting} ${brief.location} ${brief.idea}`);
  if (preset === "golden_hour") {
    return "Если солнце спрячется, остаёмся у окна или под навесом. Свет держим сбоку, баланс белого поднимаем к 5200K и открываем диафрагму на ступень.";
  }
  if (preset === "cool_daylight") {
    return "Если небо станет плоским, ищем тень от стены или навеса, чтобы вернуть объём. Отражатель остаётся с теневой стороны, вспышку в лоб не включаем.";
  }
  if (preset === "dramatic_studio" || /софтбокс|студ/.test(text)) {
    return "Если прибор не зажёгся, рисующий заменяем окном с одной стороны, контровой - лампой сзади. Вспышку в лоб не включаем: пропадёт рисунок.";
  }
  if (/улиц|витрин/.test(text)) {
    return "Если витрину выключат, переходим к ближайшей тёплой вывеске. Цвет места важнее яркости, вспышку в лоб не включаем.";
  }
  return "Если туча погасит окно, ставим тёплую лампу с той же стороны и не переводим человека к другой стене. Деталь снимаем первой, пока свет ровный.";
}

function vkFor(brief: Brief, preset: LightPreset): string {
  const who = brief.people === 0
    ? "Без людей в кадре, только предмет и его характер."
    : brief.people === 1
      ? "Один человек, внимание к жесту и паузе."
      : `В кадре ${brief.people} чел., снимаем их вместе и не строим в ряд.`;
  const light = preset === "golden_hour"
    ? "Свет как мёд: низкое солнце, длинная тень и тёплая кожа."
    : preset === "cool_daylight"
      ? "Холодный дневной свет, чистые тени и спокойный воздух."
      : preset === "dramatic_studio"
        ? "Контрастная студия: яркий рисующий, тонкий контровой и тихая тень."
        : brief.lighting
          ? `Свет по брифу: ${clip(brief.lighting, 120)}.`
          : "Свет соберём на площадке, мягко и по месту.";
  const raw = [
    `Готовим съёмку «${clip(brief.title, 80)}».`,
    brief.location ? `Место: ${clip(brief.location, 80)}.` : "",
    brief.mood ? `Настроение: ${clip(brief.mood, 80)}.` : "",
    who,
    light,
    "Если хотите такую же бережную съёмку, напишите в сообщения группы.",
  ].filter(Boolean).join(" ");
  const clipped = clip(raw, 600);
  return clipped.length >= 20 ? clipped : `${clipped} Напишите в сообщения группы.`;
}

function framingFromText(value: string): FramingKind {
  const text = norm(value);
  if (/детал|макро/.test(text)) return "detail";
  if (/общ|в рост|широк/.test(text)) return "wide";
  if (/пояс|средн/.test(text)) return "medium";
  if (/круп/.test(text)) return "closeup";
  return "medium";
}

function poseFor(framing: FramingKind, brief: Brief, title: string): string {
  if (brief.people === 0) {
    if (framing === "detail") return "Предмет близко, край не обрезан рамкой";
    if (framing === "wide") return "Предмет в своей среде, не на пустом фоне";
    return "Предмет чуть боком, чтобы был объём";
  }
  if (framing === "wide") return brief.people > 1 ? "Люди заняты делом и не стоят в ряд" : "Человек в месте, над головой есть воздух";
  if (framing === "detail") return "Руки или предмет ближе, чем лицо";
  if (framing === "closeup") {
    return /рук|глин/.test(norm(title)) ? "Руки в работе, пальцы не сжаты" : "Взгляд чуть мимо камеры, ближнее плечо ниже";
  }
  return brief.people > 1 ? "Разговор между людьми, не портрет в упор" : "Поворот в три четверти, ближнее плечо ниже";
}

function detailTitle(brief: Brief): string {
  const text = norm(`${brief.idea} ${brief.title}`);
  if (text.includes("глин")) return "След глины";
  if (text.includes("чаш")) return "Край чашки";
  if (text.includes("витрин")) return "Блик витрины";
  return "Деталь места";
}

function parseCamera(value: unknown): CameraSetup | null {
  const body = asObject(value);
  if (!body) return null;
  const focal = integer(body.focalLengthMm, 14, 200);
  const iso = integer(body.iso, 50, 6400);
  const whiteBalanceK = integer(body.whiteBalanceK, 2500, 8000);
  const note = text(body.note, 1, 280);
  if (focal === null || iso === null || whiteBalanceK === null || !note) return null;
  if (typeof body.aperture !== "string" || !/^f\/\d{1,2}(\.\d)?$/.test(body.aperture)) return null;
  if (typeof body.shutter !== "string" || !/^1\/\d{2,4}s$/.test(body.shutter)) return null;
  return { focalLengthMm: focal, aperture: body.aperture, shutter: body.shutter, iso, whiteBalanceK, note };
}

function parseLighting(value: unknown): ShootPlan["lightingSetup"] | null {
  const body = asObject(value);
  if (!body || !Array.isArray(body.sources) || body.sources.length < 2 || body.sources.length > 6) return null;
  const sources: LightSource[] = [];
  const seen = new Set<string>();
  for (const item of body.sources) {
    const source = parseSource(item);
    if (!source || seen.has(source.id)) return null;
    seen.add(source.id);
    sources.push(source);
  }
  const subject = parseSubject(asObject(body.subject));
  const cameraPos = parseCameraPos(asObject(body.cameraPos));
  if (!subject || !cameraPos) return null;
  return { sources, subject, cameraPos };
}

function parseSource(value: unknown): LightSource | null {
  const body = asObject(value);
  if (!body) return null;
  if (typeof body.id !== "string" || !/^[a-z][a-z0-9-]{0,40}$/.test(body.id)) return null;
  if (!ROLES.includes(body.role as LightRole)) return null;
  const label = text(body.label, 1, 40);
  const modifier = text(body.modifier, 1, 80);
  const power = text(body.power, 1, 40);
  const tip = text(body.tip, 1, 220);
  const x = coord(body.x);
  const y = coord(body.y);
  const angleDeg = integer(body.angleDeg, 0, 359);
  const kelvin = integer(body.kelvin, 2500, 8000);
  const distanceM = decimal(body.distanceM, 0.2, 30);
  if (!label || !modifier || !power || !tip || x === null || y === null || angleDeg === null || kelvin === null || distanceM === null) {
    return null;
  }
  return { id: body.id, role: body.role as LightRole, label, x, y, angleDeg, kelvin, modifier, power, distanceM, tip };
}

function parseSubject(body: Record<string, unknown> | null): { x: number; y: number; facingDeg: number } | null {
  if (!body) return null;
  const x = coord(body.x);
  const y = coord(body.y);
  const facingDeg = integer(body.facingDeg, 0, 359);
  if (x === null || y === null || facingDeg === null) return null;
  return { x, y, facingDeg };
}

function parseCameraPos(body: Record<string, unknown> | null): { x: number; y: number } | null {
  if (!body) return null;
  const x = coord(body.x);
  const y = coord(body.y);
  if (x === null || y === null) return null;
  return { x, y };
}

function parseStoryboard(value: unknown): StoryboardShot[] | null {
  if (!Array.isArray(value) || value.length < 1 || value.length > 8) return null;
  const shots: StoryboardShot[] = [];
  const ids = new Set<string>();
  const orders = new Set<number>();
  for (const item of value) {
    const body = asObject(item);
    if (!body) return null;
    if (typeof body.id !== "string" || !/^[a-z][a-z0-9-]{0,40}$/.test(body.id) || ids.has(body.id)) return null;
    const order = integer(body.order, 1, 8);
    if (order === null || orders.has(order)) return null;
    if (!FRAMINGS.includes(body.framing as FramingKind)) return null;
    const title = text(body.title, 1, 80);
    const angle = text(body.angle, 1, 180);
    const poseCue = text(body.poseCue, 1, 180);
    const lightingNote = text(body.lightingNote, 1, 180);
    const lensMm = integer(body.lensMm, 14, 200);
    const durationMin = integer(body.durationMin, 1, 40);
    if (!title || !angle || !poseCue || !lightingNote || lensMm === null || durationMin === null || typeof body.done !== "boolean") return null;
    ids.add(body.id);
    orders.add(order);
    shots.push({
      id: body.id,
      order,
      title,
      framing: body.framing as FramingKind,
      lensMm,
      angle,
      poseCue,
      lightingNote,
      durationMin,
      done: body.done,
    });
  }
  const sorted = [...orders].sort((a, b) => a - b);
  if (sorted.some((order, index) => order !== index + 1)) return null;
  return shots.sort((a, b) => a.order - b.order);
}

function parseTimeline(value: unknown): TimelineBlock[] | null {
  if (!Array.isArray(value) || value.length < 2 || value.length > 20) return null;
  const blocks: TimelineBlock[] = [];
  const ids = new Set<string>();
  for (const item of value) {
    const body = asObject(item);
    if (!body) return null;
    if (typeof body.id !== "string" || !/^[a-z][a-z0-9-]{0,48}$/.test(body.id) || ids.has(body.id)) return null;
    if (body.kind !== "prep" && body.kind !== "shot" && body.kind !== "relight") return null;
    const startMin = integer(body.startMin, 0, 600);
    const endMin = integer(body.endMin, 1, 640);
    const label = text(body.label, 1, 80);
    if (startMin === null || endMin === null || endMin <= startMin || !label) return null;
    if (body.shotId !== undefined && (typeof body.shotId !== "string" || !body.shotId.trim())) return null;
    ids.add(body.id);
    const block: TimelineBlock = { id: body.id, startMin, endMin, label, kind: body.kind };
    if (typeof body.shotId === "string") block.shotId = body.shotId;
    blocks.push(block);
  }
  return blocks;
}

function parseCallSheet(value: unknown): CallSheet | null {
  const body = asObject(value);
  if (!body || !Array.isArray(body.checklist) || body.checklist.length < 2 || body.checklist.length > 10) return null;
  const checklist: string[] = [];
  for (const item of body.checklist) {
    const line = text(item, 2, 120);
    if (!line) return null;
    checklist.push(line);
  }
  const backupPlan = text(body.backupPlan, 10, 600);
  const vkPromoCaption = text(body.vkPromoCaption, 20, 600);
  if (!backupPlan || !vkPromoCaption) return null;
  return { checklist, backupPlan, vkPromoCaption };
}

function asObject(value: unknown): Record<string, unknown> | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  return value as Record<string, unknown>;
}

function text(value: unknown, min: number, max: number): string | null {
  if (typeof value !== "string") return null;
  const trimmed = value.trim();
  if (trimmed.length < min || trimmed.length > max) return null;
  return trimmed;
}

function integer(value: unknown, min: number, max: number): number | null {
  if (typeof value !== "number" || !Number.isInteger(value) || value < min || value > max) return null;
  return value;
}

function decimal(value: unknown, min: number, max: number): number | null {
  if (typeof value !== "number" || !Number.isFinite(value) || value < min || value > max) return null;
  return Math.round(value * 10) / 10;
}

function coord(value: unknown): number | null {
  return decimal(value, 0, 100);
}

function clip(value: string, max: number): string {
  const trimmed = value.trim();
  return trimmed.length <= max ? trimmed : trimmed.slice(0, max).trim();
}

function capitalize(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) return trimmed;
  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
}

function norm(value: string): string {
  return value.toLowerCase().replace(/ё/g, "е");
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

function mix(a: { r: number; g: number; b: number }, b: { r: number; g: number; b: number }, t: number): { r: number; g: number; b: number } {
  const k = clamp(t, 0, 1);
  return {
    r: Math.round(a.r + (b.r - a.r) * k),
    g: Math.round(a.g + (b.g - a.g) * k),
    b: Math.round(a.b + (b.b - a.b) * k),
  };
}
