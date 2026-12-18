import { describePending, formatBrief, type AskSuccess, type Brief, type PendingChange } from "@day35/shared";

export function appendExchange(list: HTMLElement, message: string, result: AskSuccess): void {
  list.append(bubble("Вы", message));
  const item = bubble("Помощник", result.reply);
  if (result.tools.length) {
    const tools = document.createElement("p");
    tools.className = "meta";
    tools.dataset.field = "tools";
    tools.textContent = `Инструменты: ${result.tools.map((tool) => `${tool.name} (${tool.ok ? "ок" : "ошибка"}): ${tool.summary}`).join("; ")}`;
    item.append(tools);
  }
  if (result.citations.length) {
    const cites = document.createElement("p");
    cites.className = "meta";
    cites.dataset.field = "citations";
    cites.textContent = `Фрагменты: ${result.citations.map((item) => `${item.id} ${item.title}`).join("; ")}`;
    item.append(cites);
  }
  const badges = badgeRow(result);
  if (badges) item.append(badges);
  list.append(item);
}

export function appendNote(list: HTMLElement, text: string): void {
  list.append(bubble("Сервис", text));
}

export function showPending(box: HTMLElement, pending: PendingChange): void {
  const text = box.querySelector("#pending-text");
  if (text) text.textContent = describePending(pending);
  box.hidden = false;
}

export function hidePending(box: HTMLElement): void {
  const text = box.querySelector("#pending-text");
  if (text) text.textContent = "";
  box.hidden = true;
}

export function renderBriefs(list: HTMLElement, briefs: Brief[]): void {
  list.replaceChildren();
  if (!briefs.length) {
    const empty = document.createElement("li");
    empty.textContent = "Пока нет сохранённых брифов.";
    list.append(empty);
    return;
  }
  for (const brief of briefs) {
    const item = document.createElement("li");
    item.className = "bubble";
    const title = document.createElement("p");
    title.className = "brief-title";
    title.textContent = formatBrief(brief);
    const idea = document.createElement("p");
    idea.className = "brief-idea";
    idea.textContent = brief.idea;
    const open = document.createElement("button");
    open.type = "button";
    open.className = "ghost plan-open";
    open.dataset.briefId = brief.id;
    open.textContent = "План и свет";
    item.append(title, idea, open);
    list.append(item);
  }
}

function badgeRow(result: AskSuccess): HTMLParagraphElement | null {
  const labels: string[] = [];
  if (result.cached) labels.push("кэш");
  if (result.degraded) labels.push("резервный режим");
  else if (result.modelTier === "cheap") labels.push("дешёвая модель");
  else if (result.modelTier === "primary") labels.push("основная модель");
  if (!labels.length) return null;
  const row = document.createElement("p");
  row.className = "badges";
  row.dataset.field = "badges";
  for (const label of labels) {
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.textContent = label;
    row.append(badge);
  }
  return row;
}

function bubble(who: string, text: string): HTMLLIElement {
  const item = document.createElement("li");
  item.className = "bubble";
  const label = document.createElement("strong");
  label.textContent = who;
  const body = document.createElement("p");
  body.textContent = text;
  item.append(label, body);
  return item;
}
