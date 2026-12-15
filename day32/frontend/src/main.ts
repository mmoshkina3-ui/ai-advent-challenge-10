import { createAssistantClient, type ChatTurn } from "@day32/shared";
import { bindDecision, runWebAsk, runWebDecision } from "./run.js";
import { appendExchange, appendNote, hidePending, renderBriefs, showPending } from "./view.js";
import "./style.css";

const form = document.querySelector<HTMLFormElement>("#ask-form");
const message = document.querySelector<HTMLTextAreaElement>("#message");
const status = document.querySelector<HTMLElement>("#status");
const transcript = document.querySelector<HTMLElement>("#transcript");
const pending = document.querySelector<HTMLElement>("#pending");
const briefs = document.querySelector<HTMLElement>("#briefs");
const button = document.querySelector<HTMLButtonElement>("#submit");
const confirmButton = document.querySelector<HTMLButtonElement>("#confirm");
const rejectButton = document.querySelector<HTMLButtonElement>("#reject");
const banner = document.querySelector<HTMLElement>("#banner");

if (!form || !message || !status || !transcript || !pending || !briefs || !button || !confirmButton || !rejectButton || !banner) {
  throw new Error("На странице нет чата помощника");
}

const client = createAssistantClient({ baseUrl: "" });
const history: ChatTurn[] = [];
let actionId: string | null = null;
let deciding = false;

void client.health().then((health) => {
  if (!health.ok) {
    banner.hidden = false;
    banner.textContent = "Сервер не отвечает. Проверьте, что бэкенд запущен.";
    return;
  }
  if (!health.modelConfigured) {
    banner.hidden = false;
    banner.textContent = "На сервере не задан ключ модели. Список брифов откроется, а помощник ответит ошибкой.";
  }
});

const loadBriefs = async (): Promise<void> => {
  const list = await client.listBriefs();
  if (!list.ok) {
    status.textContent = list.error;
    return;
  }
  renderBriefs(briefs, list.briefs);
}

void loadBriefs();

form.addEventListener("submit", (event) => {
  event.preventDefault();
  button.disabled = true;
  status.textContent = "Думаю...";
  status.classList.add("busy");
  const text = message.value;
  void runWebAsk(client, text, history)
    .then((result) => {
      if (!result.ok) {
        status.textContent = result.error;
        status.classList.remove("busy");
        return;
      }
      history.push({ role: "user", content: text.trim() });
      history.push({ role: "assistant", content: result.reply });
      appendExchange(transcript, text.trim(), result);
      message.value = "";
      status.textContent = "";
      status.classList.remove("busy");
      if (result.pending) {
        actionId = result.pending.actionId;
        showPending(pending, result.pending);
      } else {
        actionId = null;
        hidePending(pending);
      }
    })
    .finally(() => {
      button.disabled = false;
    });
});

const decide = async (decision: "confirm" | "reject"): Promise<void> => {
  if (!actionId || deciding) return;
  deciding = true;
  const current = actionId;
  const result = await runWebDecision(client, current, decision);
  deciding = false;
  if (!result.ok) {
    status.textContent = result.error;
    return;
  }
  actionId = null;
  hidePending(pending);
  appendNote(transcript, result.message);
  history.push({ role: "assistant", content: result.message });
  status.textContent = "";
  await loadBriefs();
}

bindDecision(confirmButton, () => actionId, () => decide("confirm"));
bindDecision(rejectButton, () => actionId, () => decide("reject"));
