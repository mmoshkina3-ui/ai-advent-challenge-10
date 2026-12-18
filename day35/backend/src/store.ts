import fs from "node:fs";
import path from "node:path";
import { parseBrief, parseShootPlan, type Brief, type BriefStatus, type ShootPlan, type Shot } from "@day35/shared";

export interface BriefDraft {
  title: string;
  idea: string;
  mood?: string;
  people?: number;
  lighting?: string;
  location?: string;
  status?: BriefStatus;
  shots?: Shot[];
}

export interface BriefPatch {
  title?: string;
  idea?: string;
  mood?: string;
  people?: number;
  lighting?: string;
  location?: string;
  status?: BriefStatus;
  shots?: Shot[];
}

export interface BriefFilters {
  status?: BriefStatus;
  mood?: string;
  location?: string;
  peopleMin?: number;
  peopleMax?: number;
}

export function seedBriefs(): Brief[] {
  return [
    {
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
    },
    {
      id: "b-street",
      title: "Уличный портрет",
      idea: "Портрет на улице вечером у витрины",
      mood: "контрастный",
      people: 1,
      lighting: "свет витрины",
      location: "улица",
      status: "ready",
      shots: [
        { title: "Шаг", framing: "общий план" },
        { title: "Профиль", framing: "крупно" },
      ],
    },
    {
      id: "b-family",
      title: "Семья на кухне",
      idea: "Семейная съёмка дома на кухне",
      mood: "домашний",
      people: 3,
      lighting: "тёплая лампа",
      location: "дом",
      status: "draft",
      shots: [{ title: "Стол", framing: "средний план" }],
    },
    {
      id: "b-cup",
      title: "Чашка на столе",
      idea: "Предметная съёмка чашки",
      mood: "чистый",
      people: 0,
      lighting: "софтбокс сбоку",
      location: "стол",
      status: "draft",
      shots: [{ title: "Край чашки", framing: "деталь" }],
    },
  ];
}

export class BriefStore {
  private items: Brief[];
  private plans = new Map<string, ShootPlan>();
  private revisionValue = 1;
  private filePath: string | null = null;

  constructor(items?: Brief[]) {
    this.items = structuredClone(items ?? seedBriefs());
  }

  static open(filePath: string): BriefStore {
    let store = new BriefStore();
    if (fs.existsSync(filePath)) {
      try {
        const raw = JSON.parse(fs.readFileSync(filePath, "utf8")) as unknown;
        const body = raw && typeof raw === "object" && !Array.isArray(raw) ? raw as Record<string, unknown> : null;
        const briefs = Array.isArray(body?.briefs) ? body.briefs.map(parseBrief).filter((item): item is Brief => item !== null) : [];
        if (briefs.length) {
          store = new BriefStore(briefs);
          if (typeof body?.revision === "number" && Number.isInteger(body.revision) && body.revision > 0) {
            store.revisionValue = body.revision;
          }
          const plans = body?.plans && typeof body.plans === "object" && !Array.isArray(body.plans)
            ? body.plans as Record<string, unknown>
            : {};
          for (const [id, value] of Object.entries(plans)) {
            const plan = parseShootPlan(value);
            if (plan && plan.briefId === id && briefs.some((brief) => brief.id === id)) store.plans.set(id, plan);
          }
        }
      } catch {
        store = new BriefStore();
      }
    }
    store.filePath = filePath;
    store.persist();
    return store;
  }

  getPlan(id: string): ShootPlan | undefined {
    const plan = this.plans.get(id);
    return plan ? structuredClone(plan) : undefined;
  }

  savePlan(id: string, plan: ShootPlan): ShootPlan {
    if (!this.items.some((item) => item.id === id)) throw new Error(`Бриф ${id} не найден`);
    const next = structuredClone(plan);
    next.briefId = id;
    this.plans.set(id, next);
    this.persist();
    return structuredClone(next);
  }

  markShot(id: string, shotId: string, done: boolean): ShootPlan | null {
    const plan = this.plans.get(id);
    if (!plan) return null;
    const shot = plan.storyboard.find((item) => item.id === shotId);
    if (!shot) return null;
    shot.done = done;
    this.persist();
    return structuredClone(plan);
  }

  revision(): number {
    return this.revisionValue;
  }

  list(): Brief[] {
    return this.items.map((item) => structuredClone(item));
  }

  get(id: string): Brief | undefined {
    const found = this.items.find((item) => item.id === id);
    return found ? structuredClone(found) : undefined;
  }

  find(query: string): Brief[] {
    const needle = norm(query);
    if (!needle) return [];
    return this.items.filter((item) => hay(item).includes(needle)).map((item) => structuredClone(item));
  }

  filter(filters: BriefFilters): Brief[] {
    return this.items.filter((item) => matches(item, filters)).map((item) => structuredClone(item));
  }

  count(filters: BriefFilters): number {
    return this.items.filter((item) => matches(item, filters)).length;
  }

  create(draft: BriefDraft, id: string): Brief {
    const brief: Brief = {
      id,
      title: draft.title,
      idea: draft.idea,
      mood: draft.mood ?? "",
      people: draft.people ?? 0,
      lighting: draft.lighting ?? "",
      location: draft.location ?? "",
      status: draft.status ?? "draft",
      shots: structuredClone(draft.shots ?? []),
    };
    this.items.push(brief);
    this.revisionValue += 1;
    this.persist();
    return structuredClone(brief);
  }

  update(id: string, patch: BriefPatch): Brief {
    const index = this.items.findIndex((item) => item.id === id);
    if (index < 0) throw new Error(`Бриф ${id} не найден`);
    const current = this.items[index];
    const next: Brief = {
      ...current,
      ...defined(patch),
      shots: patch.shots ? structuredClone(patch.shots) : current.shots,
    };
    this.items[index] = next;
    this.revisionValue += 1;
    this.persist();
    return structuredClone(next);
  }

  private persist(): void {
    if (!this.filePath) return;
    const plans: Record<string, ShootPlan> = {};
    for (const [id, plan] of this.plans) plans[id] = plan;
    fs.mkdirSync(path.dirname(this.filePath), { recursive: true });
    const tmp = `${this.filePath}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify({ revision: this.revisionValue, briefs: this.items, plans }, null, 2));
    fs.renameSync(tmp, this.filePath);
  }
}

function matches(brief: Brief, filters: BriefFilters): boolean {
  if (filters.status && brief.status !== filters.status) return false;
  if (filters.mood && !norm(brief.mood).includes(norm(filters.mood))) return false;
  if (filters.location && !norm(brief.location).includes(norm(filters.location))) return false;
  if (filters.peopleMin !== undefined && brief.people < filters.peopleMin) return false;
  if (filters.peopleMax !== undefined && brief.people > filters.peopleMax) return false;
  return true;
}

function hay(brief: Brief): string {
  return norm([brief.title, brief.idea, brief.mood, brief.lighting, brief.location, brief.status].join(" "));
}

function norm(value: string): string {
  return value.toLowerCase().replace(/ё/g, "е").trim();
}

function defined(patch: BriefPatch): Partial<Brief> {
  const next: Partial<Brief> = {};
  if (patch.title !== undefined) next.title = patch.title;
  if (patch.idea !== undefined) next.idea = patch.idea;
  if (patch.mood !== undefined) next.mood = patch.mood;
  if (patch.people !== undefined) next.people = patch.people;
  if (patch.lighting !== undefined) next.lighting = patch.lighting;
  if (patch.location !== undefined) next.location = patch.location;
  if (patch.status !== undefined) next.status = patch.status;
  return next;
}
