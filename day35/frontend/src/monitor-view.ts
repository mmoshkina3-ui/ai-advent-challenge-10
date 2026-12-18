export interface WatchSummary {
  requests: number;
  errorRequests: number;
  errorRate: number;
  retries: number;
  costUsd: number;
  totalTokens: number;
  latencyMs: { p95: number; max: number };
  fault: { mode: string; latencyMs: number };
  errors: { llm_error: number; llm_timeout: number; tool_error: number; http_error: number };
}

export interface WatchAlert {
  severity: string;
  message: string;
}

export function renderSummary(node: HTMLElement, summary: WatchSummary): void {
  node.replaceChildren();
  const text = document.createElement("p");
  text.dataset.field = "summary";
  text.textContent = [
    `Запросов: ${summary.requests}`,
    `С ошибкой: ${summary.errorRequests}`,
    `Доля: ${(summary.errorRate * 100).toFixed(1)}%`,
    `Повторы: ${summary.retries}`,
    `Расход USD: ${summary.costUsd}`,
    `Токены: ${summary.totalTokens}`,
    `p95: ${summary.latencyMs.p95} мс`,
    `Поломка: ${summary.fault.mode}`,
    `llm_error ${summary.errors.llm_error}`,
    `tool_error ${summary.errors.tool_error}`,
  ].join(". ");
  node.append(text);
}

export function renderAlerts(node: HTMLElement, alerts: WatchAlert[]): void {
  node.replaceChildren();
  const title = document.createElement("p");
  title.className = "sheet";
  title.textContent = "Алерты";
  node.append(title);
  if (!alerts.length) {
    const empty = document.createElement("p");
    empty.dataset.field = "alerts";
    empty.textContent = "Срочных алертов нет.";
    node.append(empty);
    return;
  }
  const list = document.createElement("ul");
  list.dataset.field = "alerts";
  for (const alert of alerts) {
    const item = document.createElement("li");
    item.textContent = `${alert.severity}: ${alert.message}`;
    list.append(item);
  }
  node.append(list);
}

export function renderAnswer(node: HTMLElement, answer: string, tools: Array<{ name: string; ok: boolean }>): void {
  node.replaceChildren();
  const body = document.createElement("p");
  body.dataset.field = "answer";
  body.textContent = answer;
  node.append(body);
  if (!tools.length) return;
  const meta = document.createElement("p");
  meta.className = "meta";
  meta.dataset.field = "observer-tools";
  meta.textContent = `Инструменты: ${tools.map((tool) => `${tool.name} (${tool.ok ? "ок" : "ошибка"})`).join(", ")}`;
  node.append(meta);
}

export function renderFault(node: HTMLElement, fault: { mode: string; latencyMs: number }): void {
  node.textContent = `Сейчас: ${fault.mode}, задержка ${fault.latencyMs} мс`;
}

export function showPanel(
  brief: HTMLElement,
  watch: HTMLElement,
  tabBrief: HTMLElement,
  tabWatch: HTMLElement,
  which: "brief" | "watch" | "reliability" | "plan",
  reliability?: HTMLElement | null,
  tabReliability?: HTMLElement | null,
  plan?: HTMLElement | null,
  tabPlan?: HTMLElement | null,
): void {
  brief.hidden = which !== "brief";
  watch.hidden = which !== "watch";
  if (reliability) reliability.hidden = which !== "reliability";
  if (plan) plan.hidden = which !== "plan";
  tabBrief.classList.toggle("active", which === "brief");
  tabWatch.classList.toggle("active", which === "watch");
  tabReliability?.classList.toggle("active", which === "reliability");
  tabPlan?.classList.toggle("active", which === "plan");
}
