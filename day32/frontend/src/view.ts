import { describePending, formatBrief, type AskSuccess, type Brief, type PendingChange } from "@day32/shared";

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
    item.append(title, idea);
    list.append(item);
  }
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
