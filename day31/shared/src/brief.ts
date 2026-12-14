import type { BriefErrorBody, BriefFormInput, BriefPlan, BriefRequest, Shot } from "./types.js";

const IDEA_MAX = 2000;
const MOOD_MAX = 200;
const PEOPLE_MAX = 30;
const TEXT_MAX = 2000;
const TITLE_MAX = 160;
const SHOTS_MIN = 3;
const SHOTS_MAX = 8;

export function validationError(error: string): BriefErrorBody {
  return { ok: false, code: "validation", error };
}

export function parseBriefRequest(value: unknown): { ok: true; request: BriefRequest } | BriefErrorBody {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return validationError("Нужен JSON-объект с полем idea");
  }
  const body = value as Record<string, unknown>;
  if (typeof body.idea !== "string") {
    return validationError("Поле idea должно быть строкой");
  }
  const idea = body.idea.trim();
  if (!idea) {
    return validationError("Опишите идею съёмки");
  }
  if (idea.length > IDEA_MAX) {
    return validationError(`Идея длиннее ${IDEA_MAX} символов`);
  }

  const request: BriefRequest = { idea };

  if (body.mood !== undefined && body.mood !== null && body.mood !== "") {
    if (typeof body.mood !== "string") {
      return validationError("Поле mood должно быть строкой");
    }
    const mood = body.mood.trim();
    if (mood.length > MOOD_MAX) {
      return validationError(`Настроение длиннее ${MOOD_MAX} символов`);
    }
    if (mood) request.mood = mood;
  }

  if (body.people !== undefined && body.people !== null && body.people !== "") {
    const people = readPeople(body.people);
    if (typeof people !== "number") return people;
    request.people = people;
  }

  return { ok: true, request };
}

function readPeople(value: unknown): number | BriefErrorBody {
  const message = `Число людей должно быть целым от 0 до ${PEOPLE_MAX}`;
  if (typeof value === "number") {
    if (!Number.isInteger(value) || value < 0 || value > PEOPLE_MAX) return validationError(message);
    return value;
  }
  if (typeof value === "string" && /^\d+$/.test(value.trim())) {
    const parsed = Number(value.trim());
    if (parsed > PEOPLE_MAX) return validationError(message);
    return parsed;
  }
  return validationError(message);
}

export function briefRequestFromForm(input: BriefFormInput): { ok: true; request: BriefRequest } | BriefErrorBody {
  const payload: Record<string, unknown> = { idea: input.idea };
  if (input.mood !== undefined) payload.mood = input.mood;
  const people = input.people?.trim() ?? "";
  if (people) payload.people = people;
  return parseBriefRequest(payload);
}

export function parsePlanJson(text: string): { ok: true; plan: BriefPlan } | { ok: false; error: string } {
  let value: unknown;
  try {
    value = JSON.parse(unwrapFence(text));
  } catch {
    return { ok: false, error: "ответ не JSON" };
  }
  return parsePlan(value);
}

export function parsePlan(value: unknown): { ok: true; plan: BriefPlan } | { ok: false; error: string } {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, error: "корень не объект" };
  }
  const body = value as Record<string, unknown>;
  const summary = readText(body.summary, "summary", 500);
  if (typeof summary !== "string") return summary;
  const lighting = readText(body.lighting, "lighting", TEXT_MAX);
  if (typeof lighting !== "string") return lighting;
  const location = readText(body.location, "location", TEXT_MAX);
  if (typeof location !== "string") return location;
  if (!Array.isArray(body.shots)) {
    return { ok: false, error: "shots должен быть массивом" };
  }
  if (body.shots.length < SHOTS_MIN || body.shots.length > SHOTS_MAX) {
    return { ok: false, error: `в shots нужно от ${SHOTS_MIN} до ${SHOTS_MAX} кадров` };
  }
  const shots: Shot[] = [];
  for (let index = 0; index < body.shots.length; index += 1) {
    const shot = readShot(body.shots[index], index);
    if (!("title" in shot)) return shot;
    shots.push(shot);
  }
  return { ok: true, plan: { summary, lighting, location, shots } };
}

function unwrapFence(text: string): string {
  const trimmed = text.trim();
  const fenced = trimmed.match(/^```(?:json)?\s*([\s\S]*?)\s*```$/i);
  return fenced ? fenced[1].trim() : trimmed;
}

function readText(value: unknown, field: string, max: number): string | { ok: false; error: string } {
  if (typeof value !== "string") return { ok: false, error: `${field} должно быть строкой` };
  const text = value.trim();
  if (!text) return { ok: false, error: `${field} пустое` };
  if (text.length > max) return { ok: false, error: `${field} длиннее ${max} символов` };
  return text;
}

function readShot(value: unknown, index: number): Shot | { ok: false; error: string } {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, error: `кадр ${index + 1} не объект` };
  }
  const body = value as Record<string, unknown>;
  const title = readText(body.title, `shots[${index}].title`, TITLE_MAX);
  if (typeof title !== "string") return title;
  const framing = readText(body.framing, `shots[${index}].framing`, 400);
  if (typeof framing !== "string") return framing;
  const note = readText(body.note, `shots[${index}].note`, 600);
  if (typeof note !== "string") return note;
  return { title, framing, note };
}
