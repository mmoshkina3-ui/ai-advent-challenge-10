import type { AppConfig } from "./config.js";
import { completeChat, type ProviderMessage, type ProviderToolCall } from "./deepseek.js";
import type { Monitor, RequestRecord, Summary } from "./metrics.js";
import { queryPrometheus } from "./prometheus.js";
import { scrubText } from "./tools.js";

export interface ToolRun {
  name: string;
  ok: boolean;
  summary: string;
  data: unknown;
}

export interface ObserverResult {
  ok: true;
  window: string;
  question: string;
  answer: string;
  tools: Array<{ name: string; ok: boolean; summary: string }>;
  usedModel: boolean;
  note: string | null;
}

const OBSERVER_ROUNDS = 3;

export function observerToolDefinitions(): unknown[] {
  return [
    fn("query_prometheus", "Запрос к HTTP API Prometheus. range=false вызывает /api/v1/query, range=true вызывает /api/v1/query_range.", {
      query: { type: "string", description: "PromQL" },
      range: { type: "boolean", description: "true для query_range" },
      start: { type: "string" },
      end: { type: "string" },
      step: { type: "string" },
    }, ["query"]),
    fn("get_monitoring_summary", "Сводка запросов, токенов, стоимости, ошибок и поломки за окно.", {
      window: { type: "string", description: "15m, 1h или 24h" },
    }, ["window"]),
    fn("get_expensive_requests", "Самые дорогие запросы за окно.", {
      window: { type: "string" },
      limit: { type: "integer" },
    }, ["window"]),
    fn("get_slow_requests", "Самые медленные запросы за окно.", {
      window: { type: "string" },
      limit: { type: "integer" },
    }, ["window"]),
    fn("get_recent_errors", "Последние запросы с ошибкой модели, инструмента или HTTP.", {
      window: { type: "string" },
      limit: { type: "integer" },
    }, ["window"]),
    fn("get_alert_status", "Срочные алерты: доля ошибок, дневной и часовой бюджет.", {
      window: { type: "string" },
    }, ["window"]),
  ];
}

export function planObserverTools(question: string, window: string): Array<{ name: string; args: Record<string, unknown> }> {
  const text = question.toLowerCase();
  const calls: Array<{ name: string; args: Record<string, unknown> }> = [
    { name: "get_monitoring_summary", args: { window } },
    { name: "get_alert_status", args: { window } },
  ];
  const asksErrors = /ошиб|полом|происход|не работ|сбо|alert|fault|латен|медлен/.test(text);
  const asksMoney = /дорог|стоим|токен|бюджет|usd|\$|расход/.test(text);
  const asksSlow = /медлен|latency|долг|времен|тормоз/.test(text);
  if (asksErrors || (!asksMoney && !asksSlow)) {
    calls.push({ name: "get_recent_errors", args: { window, limit: 5 } });
    calls.push({ name: "query_prometheus", args: { query: "sum(rate(assistant_requests_total[5m]))" } });
  }
  if (asksMoney || (!asksErrors && !asksSlow)) {
    calls.push({ name: "get_expensive_requests", args: { window, limit: 5 } });
  }
  if (asksSlow) {
    calls.push({ name: "get_slow_requests", args: { window, limit: 5 } });
    calls.push({ name: "query_prometheus", args: { query: "histogram_quantile(0.95, sum by (le) (rate(assistant_request_duration_seconds_bucket[5m])))", range: false } });
  }
  if (!calls.some((call) => call.name === "get_expensive_requests")) {
    calls.push({ name: "get_expensive_requests", args: { window, limit: 3 } });
  }
  if (!calls.some((call) => call.name === "get_slow_requests")) {
    calls.push({ name: "get_slow_requests", args: { window, limit: 3 } });
  }
  return dedupeCalls(calls);
}

export async function executeObserverTool(options: {
  name: string;
  args: unknown;
  window: string;
  monitor: Monitor;
  config: AppConfig;
  fetchImpl: typeof fetch;
}): Promise<ToolRun> {
  const args = asRecord(options.args);
  const window = typeof args.window === "string" && args.window.trim() ? args.window.trim() : options.window;
  const limit = typeof args.limit === "number" ? args.limit : 5;
  try {
    if (options.name === "query_prometheus") {
      const result = await queryPrometheus({
        baseUrl: options.config.prometheusUrl,
        fetchImpl: options.fetchImpl,
        query: {
          query: typeof args.query === "string" ? args.query : "",
          range: args.range === true,
          start: typeof args.start === "string" ? args.start : undefined,
          end: typeof args.end === "string" ? args.end : undefined,
          step: typeof args.step === "string" ? args.step : undefined,
        },
      });
      if (!result.ok) return { name: options.name, ok: false, summary: result.error, data: { error: result.error } };
      return { name: options.name, ok: true, summary: "Ответ Prometheus получен", data: result.data };
    }
    if (options.name === "get_monitoring_summary") {
      const result = options.monitor.summary(window);
      if (!result.ok) return { name: options.name, ok: false, summary: result.error, data: result };
      return { name: options.name, ok: true, summary: `Запросов ${result.requests}, с ошибкой ${result.errorRequests}`, data: result };
    }
    if (options.name === "get_expensive_requests") {
      const result = options.monitor.listRequests({ window, sort: "cost", limit, only: "all" });
      if (!result.ok) return { name: options.name, ok: false, summary: result.error, data: result };
      return { name: options.name, ok: true, summary: `Дорогих запросов в ответе: ${result.requests.length}`, data: result };
    }
    if (options.name === "get_slow_requests") {
      const result = options.monitor.listRequests({ window, sort: "latency", limit, only: "all" });
      if (!result.ok) return { name: options.name, ok: false, summary: result.error, data: result };
      return { name: options.name, ok: true, summary: `Медленных запросов в ответе: ${result.requests.length}`, data: result };
    }
    if (options.name === "get_recent_errors") {
      const result = options.monitor.listRequests({ window, sort: "time", limit, only: "errors" });
      if (!result.ok) return { name: options.name, ok: false, summary: result.error, data: result };
      return { name: options.name, ok: true, summary: `Ошибок в ответе: ${result.requests.length}`, data: result };
    }
    if (options.name === "get_alert_status") {
      const result = options.monitor.alerts(window);
      if (!result.ok) return { name: options.name, ok: false, summary: result.error, data: result };
      return { name: options.name, ok: true, summary: result.urgent ? `Срочных алертов: ${result.alerts.length}` : "Срочных алертов нет", data: result };
    }
    return { name: options.name || "unknown", ok: false, summary: "Неизвестный инструмент наблюдателя", data: { error: "Неизвестный инструмент наблюдателя" } };
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    return { name: options.name || "unknown", ok: false, summary: message, data: { error: message } };
  }
}

export function composeAnswer(question: string, results: ToolRun[]): string {
  const lines = [
    `Вопрос: ${question.trim() || "сводка"}`,
    "Ответ собран только из данных инструментов. Числа, которых не было в инструментах, сюда не попадают.",
    `Вызваны инструменты: ${results.length ? results.map((item) => item.name).join(", ") : "нет"}.`,
  ];
  for (const result of results) {
    lines.push("");
    lines.push(`Инструмент ${result.name}: ${result.ok ? "ок" : "ошибка"}. ${result.summary}`);
    if (result.ok) lines.push(formatTool(result));
  }
  const diagnosis = diagnose(results);
  if (diagnosis) {
    lines.push("");
    lines.push(diagnosis);
  }
  if (!results.length) lines.push("Инструменты не вызывались, поэтому цифр нет.");
  return lines.join("\n");
}

export async function runObserver(options: {
  question: string;
  window: string;
  config: AppConfig;
  monitor: Monitor;
  fetchImpl?: typeof fetch;
  monitorFetch?: typeof fetch;
}): Promise<ObserverResult> {
  const question = options.question.trim();
  const monitorFetch = options.monitorFetch ?? fetch;
  if (!options.config.apiKey) {
    const planned = await runPlanned(question, options.window, options);
    return pack(question, options.window, planned, false, null);
  }
  try {
    const collected = await runModelLoop(question, options.window, options, monitorFetch);
    if (!collected.length) {
      const planned = await runPlanned(question, options.window, options);
      return pack(question, options.window, planned, true, "Модель не вызвала инструменты. Ответ собран планировщиком по данным мониторинга.");
    }
    return pack(question, options.window, collected, true, null);
  } catch (error) {
    const planned = await runPlanned(question, options.window, options);
    const message = error instanceof Error ? error.message : String(error);
    return pack(question, options.window, planned, true, `Модель наблюдателя не ответила (${message}). Ответ собран инструментами напрямую.`);
  }
}

export async function buildObserverReport(options: {
  window: string;
  config: AppConfig;
  monitor: Monitor;
  monitorFetch?: typeof fetch;
}): Promise<{ ok: true; report: Record<string, unknown>; markdown: string } | { ok: false; error: string }> {
  const preview = options.monitor.summary(options.window);
  if (!preview.ok) return preview;
  const results = await runNamed(options.window, [
    { name: "get_monitoring_summary", args: { window: options.window } },
    { name: "get_expensive_requests", args: { window: options.window, limit: 5 } },
    { name: "get_slow_requests", args: { window: options.window, limit: 5 } },
    { name: "get_recent_errors", args: { window: options.window, limit: 5 } },
    { name: "get_alert_status", args: { window: options.window } },
    { name: "query_prometheus", args: { query: "sum(rate(assistant_requests_total[5m]))" } },
  ], options);
  const markdown = composeAnswer(`Сводка за ${options.window}`, results);
  const data = (name: string) => results.find((item) => item.name === name)?.data ?? null;
  return {
    ok: true,
    markdown,
    report: {
      ok: true,
      window: options.window,
      generatedAt: new Date().toISOString(),
      summary: data("get_monitoring_summary"),
      expensive: data("get_expensive_requests"),
      slow: data("get_slow_requests"),
      errors: data("get_recent_errors"),
      alerts: data("get_alert_status"),
      prometheus: data("query_prometheus"),
      markdown,
    },
  };
}

async function runPlanned(question: string, window: string, options: {
  config: AppConfig;
  monitor: Monitor;
  monitorFetch?: typeof fetch;
}): Promise<ToolRun[]> {
  return runNamed(window, planObserverTools(question, window), options);
}

async function runNamed(window: string, calls: Array<{ name: string; args: Record<string, unknown> }>, options: {
  config: AppConfig;
  monitor: Monitor;
  monitorFetch?: typeof fetch;
}): Promise<ToolRun[]> {
  const fetchImpl = options.monitorFetch ?? fetch;
  const results: ToolRun[] = [];
  for (const call of calls) {
    results.push(await executeObserverTool({
      name: call.name,
      args: call.args,
      window,
      monitor: options.monitor,
      config: options.config,
      fetchImpl,
    }));
  }
  return results;
}

async function runModelLoop(question: string, window: string, options: {
  config: AppConfig;
  monitor: Monitor;
  fetchImpl?: typeof fetch;
}, monitorFetch: typeof fetch): Promise<ToolRun[]> {
  const messages: ProviderMessage[] = [
    { role: "system", content: observerSystem(window) },
    { role: "user", content: question },
  ];
  const tools = observerToolDefinitions();
  const collected: ToolRun[] = [];
  for (let round = 0; round < OBSERVER_ROUNDS; round += 1) {
    const turn = await completeChat({
      apiKey: options.config.apiKey,
      model: options.config.model,
      url: options.config.apiUrl,
      messages,
      tools,
      temperature: 0,
      maxTokens: 800,
      timeoutMs: options.config.timeoutMs,
      maxRetries: options.config.maxRetries,
      retryDelayMs: options.config.retryDelayMs,
      fetchImpl: options.fetchImpl,
    });
    if (!turn.toolCalls.length) break;
    const calls: ProviderToolCall[] = turn.toolCalls.map((call) => ({
      id: call.id,
      type: "function",
      function: { name: call.name, arguments: call.rawArguments },
    }));
    messages.push({ role: "assistant", content: turn.content, tool_calls: calls });
    for (const call of turn.toolCalls) {
      const parsed = parseArguments(call.rawArguments);
      const outcome = await executeObserverTool({
        name: call.name,
        args: parsed.ok ? parsed.value : {},
        window,
        monitor: options.monitor,
        config: options.config,
        fetchImpl: monitorFetch,
      });
      if (!parsed.ok) {
        collected.push({ name: call.name || "unknown", ok: false, summary: "Аргументы инструмента не JSON", data: { error: "Аргументы инструмента не JSON" } });
      } else {
        collected.push(outcome);
      }
      messages.push({
        role: "tool",
        tool_call_id: call.id,
        content: scrubText(JSON.stringify(parsed.ok ? outcome.data : { ok: false, error: "Аргументы инструмента не JSON" }), options.config.apiKey),
      });
    }
  }
  return collected;
}

function pack(question: string, window: string, results: ToolRun[], usedModel: boolean, note: string | null): ObserverResult {
  return {
    ok: true,
    window,
    question,
    answer: composeAnswer(question, results),
    tools: results.map((item) => ({ name: item.name, ok: item.ok, summary: item.summary })),
    usedModel,
    note,
  };
}

function diagnose(results: ToolRun[]): string | null {
  const summary = findData(results, "get_monitoring_summary");
  if (!summary || typeof summary !== "object") return null;
  const record = summary as Summary;
  if (!record.fault) return null;
  const errors = findData(results, "get_recent_errors");
  const errorRows = requestsOf(errors);
  if (record.fault.mode === "none") {
    return `Режим поломки выключен (none). Запросов с ошибкой в сводке: ${record.errorRequests} из ${record.requests}.`;
  }
  if (record.fault.mode === "high_latency") {
    const slow = requestsOf(findData(results, "get_slow_requests"));
    const slowest = slow[0];
    const tail = slowest ? ` Самый медленный запрос ${slowest.id} занял ${slowest.durationMs} мс.` : "";
    return `Включена поломка high_latency: перед ответом модели добавляется задержка ${record.fault.latencyMs} мс.${tail}`;
  }
  if (record.fault.mode === "llm_error") {
    const matched = errorRows.filter((row) => row.errorType === "llm_error" || row.faultMode === "llm_error").length;
    if (matched === 0 && record.errorRequests === 0) {
      return `Режим поломки llm_error включён, но в окне нет запросов с ошибкой llm_error: запросов ${record.requests}, с ошибкой ${record.errorRequests}. По логу модель с этой поломкой ещё не вызывалась.`;
    }
    return `Включена поломка llm_error: провайдер модели отвечает 503, сервер повторяет вызов и пишет ошибку llm_error. В последних ошибках таких запросов: ${matched}. В сводке запросов с ошибкой: ${record.errorRequests} из ${record.requests}.`;
  }
  if (record.fault.mode === "tool_error") {
    const matched = errorRows.filter((row) => row.tools.some((tool) => tool.status === "error") || row.faultMode === "tool_error").length;
    if (matched === 0 && record.errorRequests === 0) {
      return `Режим поломки tool_error включён, но в окне нет сбоев инструментов: запросов ${record.requests}, с ошибкой ${record.errorRequests}.`;
    }
    return `Включена поломка tool_error: первый инструмент запроса (часто filter_briefs или get_brief) возвращает ошибку. Таких запросов среди последних ошибок: ${matched}. В сводке запросов с ошибкой: ${record.errorRequests} из ${record.requests}.`;
  }
  return null;
}

function formatTool(result: ToolRun): string {
  if (result.name === "get_monitoring_summary") return formatSummary(result.data);
  if (result.name === "get_alert_status") return formatAlerts(result.data);
  if (result.name === "get_expensive_requests" || result.name === "get_slow_requests" || result.name === "get_recent_errors") {
    return formatRequests(result.data);
  }
  if (result.name === "query_prometheus") return `Prometheus: ${JSON.stringify(result.data).slice(0, 500)}`;
  return JSON.stringify(result.data).slice(0, 500);
}

function formatSummary(data: unknown): string {
  if (!data || typeof data !== "object") return "Сводки нет.";
  const summary = data as Summary;
  const tools = summary.tools.map((tool) => `${tool.name} ок ${tool.ok}, ошибка ${tool.error}`).join("; ") || "инструменты не вызывались";
  return [
    `Запросов: ${summary.requests}. С ошибкой: ${summary.errorRequests}. Доля ошибок: ${(summary.errorRate * 100).toFixed(1)}%.`,
    `Повторы: ${summary.retries}. Расход USD: ${summary.costUsd}. Токены: prompt ${summary.promptTokens}, completion ${summary.completionTokens}, всего ${summary.totalTokens}.`,
    `Оценка токенов стоит на ${summary.estimatedCalls} из ${summary.llmCalls} вызовов модели.`,
    `Время, мс: среднее ${summary.latencyMs.avg}, p50 ${summary.latencyMs.p50}, p95 ${summary.latencyMs.p95}, максимум ${summary.latencyMs.max}.`,
    `Ошибки по типам: llm_error ${summary.errors.llm_error}, llm_timeout ${summary.errors.llm_timeout}, tool_error ${summary.errors.tool_error}, http_error ${summary.errors.http_error}.`,
    `Расход сегодня UTC $${summary.spendTodayUsd} при бюджете $${summary.budgetDailyUsd}. За час $${summary.spendHourUsd} при бюджете $${summary.budgetHourlyUsd}.`,
    `Поломка: ${summary.fault.mode}, задержка ${summary.fault.latencyMs} мс.`,
    `Инструменты: ${tools}.`,
  ].join(" ");
}

function formatAlerts(data: unknown): string {
  const record = asRecord(data);
  const alerts = Array.isArray(record.alerts) ? record.alerts : [];
  if (!alerts.length) return "Срочных алертов нет.";
  return alerts.map((item) => {
    const alert = asRecord(item);
    return `${String(alert.severity || "urgent")}: ${String(alert.message || alert.title || "")}`;
  }).join(" ");
}

function formatRequests(data: unknown): string {
  const rows = requestsOf(data);
  if (!rows.length) return "В этом окне таких запросов нет.";
  return rows.map((row) => `${row.id}: ${row.durationMs} мс, $${row.costUsd}, статус ${row.status}, ошибка ${row.errorType || "нет"}, поломка ${row.faultMode}, «${row.message}»`).join("; ");
}

function requestsOf(data: unknown): RequestRecord[] {
  const record = asRecord(data);
  return Array.isArray(record.requests) ? record.requests as RequestRecord[] : [];
}

function findData(results: ToolRun[], name: string): unknown {
  return results.find((item) => item.name === name && item.ok)?.data ?? null;
}

function observerSystem(window: string): string {
  return [
    "Ты наблюдатель сервиса брифов. Отвечай по-русски.",
    "Цифры бери только из инструментов. Если инструмента не хватает, вызови его, не выдумывай расход, задержку и число ошибок.",
    `Окно по умолчанию: ${window}.`,
    "Для причины поломки посмотри сводку, алерты и последние ошибки. Prometheus вызывай через query_prometheus.",
  ].join("\n");
}

function parseArguments(raw: string): { ok: true; value: unknown } | { ok: false } {
  try {
    return { ok: true, value: JSON.parse(raw) };
  } catch {
    return { ok: false };
  }
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" ? value as Record<string, unknown> : {};
}

function dedupeCalls(calls: Array<{ name: string; args: Record<string, unknown> }>): Array<{ name: string; args: Record<string, unknown> }> {
  const seen = new Set<string>();
  const out: Array<{ name: string; args: Record<string, unknown> }> = [];
  for (const call of calls) {
    const key = `${call.name}:${JSON.stringify(call.args)}`;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(call);
  }
  return out;
}

function fn(name: string, description: string, properties: Record<string, unknown>, required: string[]): unknown {
  return {
    type: "function",
    function: {
      name,
      description,
      parameters: { type: "object", additionalProperties: false, properties, required },
    },
  };
}
