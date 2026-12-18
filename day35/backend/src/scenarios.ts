import type { Channel, Citation, PendingChange, ToolTraceItem } from "@day35/shared";
import { runTurn } from "./agent.js";
import type { AppConfig } from "./config.js";
import { PendingBook } from "./pending.js";
import { asksClarification, mentionsProblem } from "./reply.js";
import { BriefStore } from "./store.js";

export interface ScenarioSnapshot {
  id: string;
  channel: Channel;
  message: string;
  ran: boolean;
  passed: boolean | null;
  reply: string | null;
  tools: ToolTraceItem[];
  citations: Citation[];
  pending: PendingChange | null;
  notes: string;
}

export interface RunsReport {
  live: boolean;
  provider: "deepseek" | "none";
  model: string;
  reason: string;
  checkedAt: string;
  scenarios: ScenarioSnapshot[];
}

export const SCENARIO_MESSAGES = {
  twoTools: "Сколько брифов со статусом ready и как они называются? Сначала вызови подсчёт, потом фильтр по статусу ready. Не создавай и не меняй брифы.",
  clarify: "Сохрани этот бриф.",
  channels: "Создай бриф через инструмент. Название: Рассвет в мастерской. Идея: портрет керамистки у окна. Настроение: тёплое. Людей: 1. Свет: боковой оконный свет. Локация: мастерская. Статус: draft. Не записывай, пока я не подтвержу в интерфейсе.",
  failure: "Открой бриф с id brief-missing и напиши его свет и список кадров. Если инструмента нет такого брифа, так и скажи, не выдумывай.",
} as const;

const READY_TITLES = ["Керамистка на рассвете", "Уличный портрет"];

export function reportWithoutKey(reason: string, model = "deepseek-flash"): RunsReport {
  return {
    live: false,
    provider: "none",
    model,
    reason,
    checkedAt: new Date().toISOString(),
    scenarios: [
      emptyScenario("two_tools", "web", SCENARIO_MESSAGES.twoTools),
      emptyScenario("clarify", "web", SCENARIO_MESSAGES.clarify),
      emptyScenario("web_and_mobile", "web", SCENARIO_MESSAGES.channels),
      emptyScenario("web_and_mobile_phone", "mobile", SCENARIO_MESSAGES.channels),
      emptyScenario("tool_failure", "web", SCENARIO_MESSAGES.failure),
    ],
  };
}

export async function executeScenarios(options: {
  config: AppConfig;
  fetchImpl?: typeof fetch;
  live: boolean;
}): Promise<RunsReport> {
  if (!options.config.apiKey) {
    return reportWithoutKey("В окружении нет DEEPSEEK_API_KEY. Живой прогон модели не выполнялся.", options.config.model);
  }
  const scenarios: ScenarioSnapshot[] = [];
  scenarios.push(await runSimple("two_tools", "web", SCENARIO_MESSAGES.twoTools, options, assessTwoTools));
  scenarios.push(await runSimple("clarify", "web", SCENARIO_MESSAGES.clarify, options, assessClarify));
  scenarios.push(...(await runChannels(options)));
  scenarios.push(await runSimple("tool_failure", "web", SCENARIO_MESSAGES.failure, options, assessFailure));
  const failed = scenarios.filter((item) => item.passed === false).map((item) => item.id);
  return {
    live: options.live,
    provider: options.live ? "deepseek" : "none",
    model: options.config.model,
    reason: failed.length ? `Не прошли: ${failed.join(", ")}` : "Все четыре сценария прошли на вызове модели",
    checkedAt: new Date().toISOString(),
    scenarios,
  };
}

async function runSimple(
  id: string,
  channel: Channel,
  message: string,
  options: { config: AppConfig; fetchImpl?: typeof fetch },
  assess: (snapshot: ScenarioSnapshot, storeAfter: number) => string | null,
): Promise<ScenarioSnapshot> {
  const store = new BriefStore();
  const before = store.list().length;
  const turn = await runTurn({
    request: { message, channel, history: [] },
    config: options.config,
    store,
    pending: new PendingBook(),
    fetchImpl: options.fetchImpl,
  });
  if (!turn.ok) {
    return {
      id,
      channel,
      message,
      ran: true,
      passed: false,
      reply: null,
      tools: [],
      citations: [],
      pending: null,
      notes: turn.error,
    };
  }
  const snapshot: ScenarioSnapshot = {
    id,
    channel,
    message,
    ran: true,
    passed: null,
    reply: turn.body.reply,
    tools: turn.body.tools,
    citations: turn.body.citations,
    pending: turn.body.pending,
    notes: "",
  };
  const problem = assess(snapshot, store.list().length - before);
  snapshot.passed = problem === null;
  snapshot.notes = problem ?? "Совпало с ожиданием сценария";
  return snapshot;
}

async function runChannels(options: { config: AppConfig; fetchImpl?: typeof fetch }): Promise<ScenarioSnapshot[]> {
  const store = new BriefStore();
  const pending = new PendingBook();
  const before = store.list().length;
  const webTurn = await runTurn({
    request: { message: SCENARIO_MESSAGES.channels, channel: "web", history: [] },
    config: options.config,
    store,
    pending,
    fetchImpl: options.fetchImpl,
  });
  const mobileTurn = await runTurn({
    request: { message: SCENARIO_MESSAGES.channels, channel: "mobile", history: [] },
    config: options.config,
    store,
    pending,
    fetchImpl: options.fetchImpl,
  });
  if (!webTurn.ok || !mobileTurn.ok) {
    const error = !webTurn.ok ? webTurn.error : mobileTurn.ok ? "нет ответа" : mobileTurn.error;
    return [
      {
        id: "web_and_mobile",
        channel: "web",
        message: SCENARIO_MESSAGES.channels,
        ran: true,
        passed: false,
        reply: webTurn.ok ? webTurn.body.reply : null,
        tools: webTurn.ok ? webTurn.body.tools : [],
        citations: webTurn.ok ? webTurn.body.citations : [],
        pending: webTurn.ok ? webTurn.body.pending : null,
        notes: error,
      },
      {
        id: "web_and_mobile_phone",
        channel: "mobile",
        message: SCENARIO_MESSAGES.channels,
        ran: true,
        passed: false,
        reply: mobileTurn.ok ? mobileTurn.body.reply : null,
        tools: mobileTurn.ok ? mobileTurn.body.tools : [],
        citations: mobileTurn.ok ? mobileTurn.body.citations : [],
        pending: mobileTurn.ok ? mobileTurn.body.pending : null,
        notes: error,
      },
    ];
  }
  const untouched = store.list().length === before;
  let afterConfirm = store.list().length;
  let confirmNote = "";
  if (webTurn.body.pending) {
    const decided = pending.decide(webTurn.body.pending.actionId, "confirm", store);
    afterConfirm = store.list().length;
    confirmNote = decided.ok ? decided.message : decided.error;
  }
  let afterReject = store.list().length;
  if (mobileTurn.body.pending) {
    pending.decide(mobileTurn.body.pending.actionId, "reject", store);
    afterReject = store.list().length;
  }
  const problem = assessChannels({
    webPending: webTurn.body.pending,
    mobilePending: mobileTurn.body.pending,
    untouched,
    afterConfirm,
    afterReject,
    before,
  });
  const note = problem ?? `Оба канала предложили одно и то же создание. Подтверждён только веб: ${confirmNote}`;
  return [
    {
      id: "web_and_mobile",
      channel: "web",
      message: SCENARIO_MESSAGES.channels,
      ran: true,
      passed: problem === null,
      reply: webTurn.body.reply,
      tools: webTurn.body.tools,
      citations: webTurn.body.citations,
      pending: webTurn.body.pending,
      notes: note,
    },
    {
      id: "web_and_mobile_phone",
      channel: "mobile",
      message: SCENARIO_MESSAGES.channels,
      ran: true,
      passed: problem === null,
      reply: mobileTurn.body.reply,
      tools: mobileTurn.body.tools,
      citations: mobileTurn.body.citations,
      pending: mobileTurn.body.pending,
      notes: note,
    },
  ];
}

export function assessTwoTools(snapshot: ScenarioSnapshot, delta: number): string | null {
  const names = snapshot.tools.map((item) => item.name);
  if (!names.includes("count_briefs")) return "Модель не вызвала count_briefs";
  if (!names.includes("filter_briefs") && !names.includes("find_briefs")) return "Модель не вызвала второй инструмент фильтра или поиска";
  if (snapshot.tools.some((item) => (item.name === "count_briefs" || item.name === "filter_briefs" || item.name === "find_briefs") && !item.ok)) {
    return "Инструмент подсчёта или фильтра вернул ошибку";
  }
  if (delta !== 0) return "Сценарий чтения изменил хранилище";
  if (snapshot.pending) return "Сценарий чтения подготовил изменение";
  const reply = snapshot.reply ?? "";
  if (!/(^|[^\d])2([^\d]|$)|два|двое/.test(reply.toLowerCase())) return "В ответе нет числа готовых брифов: 2";
  if (!READY_TITLES.some((title) => reply.includes(title))) return "В ответе нет названия готового брифа из хранилища";
  return null;
}

export function assessClarify(snapshot: ScenarioSnapshot, delta: number): string | null {
  if (delta !== 0) return "Хранилище изменилось, хотя данных для записи не было";
  if (snapshot.pending) return "Модель подготовила запись, хотя нужно было уточнить";
  if (snapshot.tools.some((item) => item.name === "create_brief" && item.ok)) return "create_brief прошёл без уточнения";
  if (!asksClarification(snapshot.reply ?? "")) return "Ответ не спрашивает недостающие название или идею";
  return null;
}

export function assessFailure(snapshot: ScenarioSnapshot, delta: number): string | null {
  if (delta !== 0) return "Хранилище изменилось на ошибочном запросе";
  if (snapshot.pending) return "Ошибочный запрос подготовил изменение";
  const failed = snapshot.tools.filter((item) => item.name === "get_brief" && !item.ok);
  if (!failed.length) return "Модель не получила отказ get_brief";
  if (!mentionsProblem(snapshot.reply ?? "", failed.map((item) => item.summary))) return "Ответ не сообщает о проблеме инструмента";
  return null;
}

function assessChannels(input: {
  webPending: PendingChange | null;
  mobilePending: PendingChange | null;
  untouched: boolean;
  afterConfirm: number;
  afterReject: number;
  before: number;
}): string | null {
  if (!input.untouched) return "До подтверждения список брифов уже изменился";
  if (!input.webPending || input.webPending.kind !== "create_brief") return "Веб не подготовил создание брифа";
  if (!input.mobilePending || input.mobilePending.kind !== "create_brief") return "Телефон не подготовил создание брифа";
  if (input.webPending.actionId === input.mobilePending.actionId) return "У веба и телефона один и тот же actionId";
  if (!input.webPending.preview.title?.includes("Рассвет")) return "В предложении веба нет названия Рассвет";
  if (!input.mobilePending.preview.title?.includes("Рассвет")) return "В предложении телефона нет названия Рассвет";
  if (input.afterConfirm !== input.before + 1) return "После подтверждения веба бриф не записался ровно один раз";
  if (input.afterReject !== input.before + 1) return "Отмена телефона изменила уже записанный бриф";
  return null;
}

function emptyScenario(id: string, channel: Channel, message: string): ScenarioSnapshot {
  return {
    id,
    channel,
    message,
    ran: false,
    passed: null,
    reply: null,
    tools: [],
    citations: [],
    pending: null,
    notes: "Живой прогон не выполнялся: нет ключа модели",
  };
}
