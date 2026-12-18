import { randomBytes } from "node:crypto";
import type { Brief, PendingChange } from "@day34/shared";
import type { BriefDraft, BriefPatch, BriefStore } from "./store.js";

export interface IdFactory {
  action(): string;
  brief(): string;
}

interface StoredAction {
  kind: "create_brief" | "update_brief";
  briefId: string;
  draft?: BriefDraft;
  patch?: BriefPatch;
  summary: string;
  preview: PendingChange["preview"];
  status: "pending" | "confirmed" | "rejected" | "expired";
  createdAt: number;
}

export type DecideResult =
  | { ok: true; status: 200; decision: "confirm"; applied: true; brief: Brief; message: string }
  | { ok: true; status: 200; decision: "reject"; applied: false; brief: null; message: string }
  | { ok: false; status: number; code: "not_found" | "conflict"; error: string };

export function randomId(prefix: string): string {
  return `${prefix}-${randomBytes(8).toString("hex")}`;
}

export class PendingBook {
  private items = new Map<string, StoredAction>();

  constructor(
    private ids: IdFactory = { action: () => randomId("act"), brief: () => randomId("b") },
    private now: () => number = () => Date.now(),
    private ttlMs = 30 * 60 * 1000,
  ) {}

  stageCreate(draft: BriefDraft): PendingChange {
    const briefId = this.ids.brief();
    const actionId = this.ids.action();
    const summary = `Создать бриф «${draft.title}». Идея: ${draft.idea}. Запись не сделана.`;
    const preview: PendingChange["preview"] = {
      id: briefId,
      title: draft.title,
      idea: draft.idea,
      mood: draft.mood,
      people: draft.people,
      lighting: draft.lighting,
      location: draft.location,
      status: draft.status ?? "draft",
      shots: draft.shots ? structuredClone(draft.shots) : undefined,
    };
    this.items.set(actionId, {
      kind: "create_brief",
      briefId,
      draft: structuredClone(draft),
      summary,
      preview,
      status: "pending",
      createdAt: this.now(),
    });
    return { actionId, kind: "create_brief", summary, preview };
  }

  stageUpdate(id: string, patch: BriefPatch, current: Brief): PendingChange {
    const actionId = this.ids.action();
    const fields = patchLabels(patch);
    const summary = `Изменить бриф «${current.title}» (${id}): ${fields}. Запись не сделана.`;
    const preview: PendingChange["preview"] = {
      id,
      title: patch.title ?? current.title,
      idea: patch.idea ?? current.idea,
      mood: patch.mood ?? current.mood,
      people: patch.people ?? current.people,
      lighting: patch.lighting ?? current.lighting,
      location: patch.location ?? current.location,
      status: patch.status ?? current.status,
      shots: patch.shots ? structuredClone(patch.shots) : structuredClone(current.shots),
    };
    this.items.set(actionId, {
      kind: "update_brief",
      briefId: id,
      patch: structuredClone(patch),
      summary,
      preview,
      status: "pending",
      createdAt: this.now(),
    });
    return { actionId, kind: "update_brief", summary, preview };
  }

  decide(actionId: string, decision: "confirm" | "reject", store: BriefStore): DecideResult {
    const item = this.items.get(actionId);
    if (!item) return { ok: false, status: 404, code: "not_found", error: "Такого подтверждения нет" };
    if (item.status !== "pending") {
      return { ok: false, status: 409, code: "conflict", error: "Это подтверждение уже использовано" };
    }
    if (this.now() - item.createdAt > this.ttlMs) {
      item.status = "expired";
      return { ok: false, status: 409, code: "conflict", error: "Подтверждение устарело, изменение не записано" };
    }
    if (decision === "reject") {
      item.status = "rejected";
      return { ok: true, status: 200, decision: "reject", applied: false, brief: null, message: "Изменение отменено, данные не менялись." };
    }
    try {
      const brief = item.kind === "create_brief"
        ? store.create(item.draft as BriefDraft, item.briefId)
        : store.update(item.briefId, item.patch as BriefPatch);
      item.status = "confirmed";
      return {
        ok: true,
        status: 200,
        decision: "confirm",
        applied: true,
        brief,
        message: `Бриф «${brief.title}» записан.`,
      };
    } catch (error) {
      const message = error instanceof Error ? error.message : "Не удалось записать";
      return { ok: false, status: 409, code: "conflict", error: `${message}. Изменение не записано` };
    }
  }
}

function patchLabels(patch: BriefPatch): string {
  const labels: string[] = [];
  if (patch.title !== undefined) labels.push("название");
  if (patch.idea !== undefined) labels.push("идея");
  if (patch.mood !== undefined) labels.push("настроение");
  if (patch.people !== undefined) labels.push("число людей");
  if (patch.lighting !== undefined) labels.push("свет");
  if (patch.location !== undefined) labels.push("локация");
  if (patch.status !== undefined) labels.push("статус");
  if (patch.shots !== undefined) labels.push("кадры");
  return labels.join(", ");
}
