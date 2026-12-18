import type { AskRequest, Brief, BriefListSuccess, ChatTurn, ConfirmRequest, ErrorBody, PendingChange, Shot } from "./types.js";

const MESSAGE_MAX = 2000;
const HISTORY_MAX = 8;
const ACTION_MAX = 80;

export function validationError(error: string): ErrorBody {
  return { ok: false, code: "validation", error };
}

export function parseAsk(value: unknown): { ok: true; request: AskRequest } | ErrorBody {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return validationError("Нужен JSON-объект с полем message");
  }
  const body = value as Record<string, unknown>;
  if (typeof body.message !== "string") {
    return validationError("Поле message должно быть строкой");
  }
  const message = body.message.trim();
  if (!message) return validationError("Напишите сообщение");
  if (message.length > MESSAGE_MAX) return validationError(`Сообщение длиннее ${MESSAGE_MAX} символов`);
  if (body.channel !== "web" && body.channel !== "mobile") {
    return validationError("Поле channel должно быть web или mobile");
  }
  let history: ChatTurn[] | undefined;
  if (body.history !== undefined) {
    const parsed = parseHistory(body.history);
    if (!parsed.ok) return parsed;
    if (parsed.history.length) history = parsed.history;
  }
  const request: AskRequest = { message, channel: body.channel, history };
  if (typeof body.userId === "string" && body.userId.trim()) request.userId = body.userId.trim().slice(0, 80);
  if (body.profile === "baseline" || body.profile === "optimized") request.profile = body.profile;
  return { ok: true, request };
}

export function parseConfirm(value: unknown): { ok: true; request: ConfirmRequest } | ErrorBody {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return validationError("Нужен JSON-объект с подтверждением");
  }
  const body = value as Record<string, unknown>;
  if (typeof body.actionId !== "string" || !body.actionId.trim()) {
    return validationError("Нужен actionId");
  }
  const actionId = body.actionId.trim();
  if (actionId.length > ACTION_MAX) return validationError("actionId слишком длинный");
  if (body.decision !== "confirm" && body.decision !== "reject") {
    return validationError("decision должен быть confirm или reject");
  }
  return { ok: true, request: { actionId, decision: body.decision } };
}

function parseHistory(value: unknown): { ok: true; history: ChatTurn[] } | ErrorBody {
  if (!Array.isArray(value)) return validationError("history должен быть массивом");
  const history: ChatTurn[] = [];
  for (const item of value.slice(-HISTORY_MAX)) {
    if (!item || typeof item !== "object" || Array.isArray(item)) {
      return validationError("Реплика в history должна быть объектом");
    }
    const turn = item as Record<string, unknown>;
    if (turn.role !== "user" && turn.role !== "assistant") {
      return validationError("Роль в history должна быть user или assistant");
    }
    if (typeof turn.content !== "string") return validationError("Текст реплики должен быть строкой");
    const content = turn.content.trim();
    if (!content) continue;
    if (content.length > MESSAGE_MAX) return validationError(`Реплика длиннее ${MESSAGE_MAX} символов`);
    history.push({ role: turn.role, content });
  }
  return { ok: true, history };
}

export function parseBriefList(value: unknown): BriefListSuccess | ErrorBody {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return { ok: false, code: "upstream", error: "Сервер вернул список не объектом" };
  }
  const body = value as Record<string, unknown>;
  if (body.ok === false) return readError(body);
  if (body.ok !== true || !Array.isArray(body.briefs)) {
    return { ok: false, code: "upstream", error: "Сервер вернул список не по формату" };
  }
  const briefs: Brief[] = [];
  for (const item of body.briefs) {
    const brief = parseBrief(item);
    if (!brief) return { ok: false, code: "upstream", error: "В списке бриф не по формату" };
    briefs.push(brief);
  }
  return { ok: true, briefs };
}

export function parseBrief(value: unknown): Brief | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const body = value as Record<string, unknown>;
  if (typeof body.id !== "string" || !body.id.trim()) return null;
  if (typeof body.title !== "string" || !body.title.trim()) return null;
  if (typeof body.idea !== "string" || !body.idea.trim()) return null;
  if (typeof body.mood !== "string") return null;
  if (typeof body.people !== "number" || !Number.isInteger(body.people) || body.people < 0) return null;
  if (typeof body.lighting !== "string") return null;
  if (typeof body.location !== "string") return null;
  if (body.status !== "draft" && body.status !== "ready") return null;
  if (!Array.isArray(body.shots)) return null;
  const shots: Shot[] = [];
  for (const shot of body.shots) {
    if (!shot || typeof shot !== "object" || Array.isArray(shot)) return null;
    const row = shot as Record<string, unknown>;
    if (typeof row.title !== "string" || !row.title.trim()) return null;
    if (typeof row.framing !== "string" || !row.framing.trim()) return null;
    shots.push({ title: row.title.trim(), framing: row.framing.trim() });
  }
  return {
    id: body.id.trim(),
    title: body.title.trim(),
    idea: body.idea.trim(),
    mood: body.mood,
    people: body.people,
    lighting: body.lighting,
    location: body.location,
    status: body.status,
    shots,
  };
}

export function parsePending(value: unknown): PendingChange | null | undefined {
  if (value === null) return null;
  if (!value || typeof value !== "object" || Array.isArray(value)) return undefined;
  const body = value as Record<string, unknown>;
  if (typeof body.actionId !== "string" || !body.actionId.trim()) return undefined;
  if (body.kind !== "create_brief" && body.kind !== "update_brief") return undefined;
  if (typeof body.summary !== "string" || !body.summary.trim()) return undefined;
  if (!body.preview || typeof body.preview !== "object" || Array.isArray(body.preview)) return undefined;
  return {
    actionId: body.actionId.trim(),
    kind: body.kind,
    summary: body.summary.trim(),
    preview: body.preview as PendingChange["preview"],
  };
}

export function readError(record: Record<string, unknown>): ErrorBody {
  const error = typeof record.error === "string" && record.error.trim() ? record.error.trim() : "Сервер вернул ошибку";
  const code = record.code;
  if (
    code === "validation" ||
    code === "no_key" ||
    code === "upstream" ||
    code === "network" ||
    code === "not_found" ||
    code === "conflict" ||
    code === "rate_limited" ||
    code === "budget_exceeded" ||
    code === "queue_full"
  ) {
    return { ok: false, code, error };
  }
  return { ok: false, code: "upstream", error };
}
