import { createAssistantClient, type ChatTurn } from "@day33/shared";
import { renderAlerts, renderAnswer, renderFault, renderSummary, showPanel, type WatchSummary } from "./monitor-view.js";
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

const panelBrief = document.querySelector<HTMLElement>("#panel-brief");
const panelWatch = document.querySelector<HTMLElement>("#panel-watch");
const tabBrief = document.querySelector<HTMLButtonElement>("#tab-brief");
const tabWatch = document.querySelector<HTMLButtonElement>("#tab-watch");
const watchWindow = document.querySelector<HTMLSelectElement>("#watch-window");
const watchQuestion = document.querySelector<HTMLTextAreaElement>("#watch-question");
const watchAsk = document.querySelector<HTMLButtonElement>("#watch-ask");
const watchStatus = document.querySelector<HTMLElement>("#watch-status");
const watchAnswer = document.querySelector<HTMLElement>("#watch-answer");
const watchAlerts = document.querySelector<HTMLElement>("#watch-alerts");
const watchSummary = document.querySelector<HTMLElement>("#watch-summary");
const faultMode = document.querySelector<HTMLSelectElement>("#fault-mode");
const faultLatency = document.querySelector<HTMLInputElement>("#fault-latency");
const faultApply = document.querySelector<HTMLButtonElement>("#fault-apply");
const faultState = document.querySelector<HTMLElement>("#fault-state");
const linkPrometheus = document.querySelector<HTMLAnchorElement>("#link-prometheus");
const linkGrafana = document.querySelector<HTMLAnchorElement>("#link-grafana");

if (panelBrief && panelWatch && tabBrief && tabWatch && watchWindow && watchQuestion && watchAsk && watchStatus && watchAnswer && watchAlerts && watchSummary && faultMode && faultLatency && faultApply && faultState && linkPrometheus && linkGrafana) {
  const host = window.location.hostname || "127.0.0.1";
  const applyLinks = (prometheusPort: number, grafanaPort: number) => {
    linkPrometheus.href = `${window.location.protocol}//${host}:${prometheusPort}`;
    linkGrafana.href = `${window.location.protocol}//${host}:${grafanaPort}`;
  };
  applyLinks(9090, 3000);

  const refreshWatch = async (): Promise<void> => {
    const windowName = watchWindow.value || "1h";
    const [meta, summary, alerts, fault] = await Promise.all([
      fetch("/api/monitoring/meta").then((response) => response.json()).catch(() => null),
      fetch(`/api/monitoring/summary?window=${encodeURIComponent(windowName)}`).then((response) => response.json()).catch(() => null),
      fetch(`/api/monitoring/alerts?window=${encodeURIComponent(windowName)}`).then((response) => response.json()).catch(() => null),
      fetch("/api/monitoring/fault").then((response) => response.json()).catch(() => null),
    ]);
    if (meta && typeof meta.prometheusPort === "number" && typeof meta.grafanaPort === "number") {
      applyLinks(meta.prometheusPort, meta.grafanaPort);
    }
    if (summary?.ok) renderSummary(watchSummary, summary as WatchSummary);
    renderAlerts(watchAlerts, Array.isArray(alerts?.alerts) ? alerts.alerts : []);
    if (fault?.fault) {
      renderFault(faultState, fault.fault);
      faultMode.value = fault.fault.mode;
      faultLatency.value = String(fault.fault.latencyMs);
    }
  };

  tabBrief.addEventListener("click", () => showPanel(panelBrief, panelWatch, tabBrief, tabWatch, "brief"));
  tabWatch.addEventListener("click", () => {
    showPanel(panelBrief, panelWatch, tabBrief, tabWatch, "watch");
    void refreshWatch();
  });
  watchWindow.addEventListener("change", () => void refreshWatch());

  faultApply.addEventListener("click", () => {
    faultApply.disabled = true;
    const latencyMs = Number(faultLatency.value);
    void fetch("/api/monitoring/fault", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: faultMode.value, latencyMs: Number.isInteger(latencyMs) ? latencyMs : 800 }),
    })
      .then((response) => response.json())
      .then((body) => {
        if (body?.fault) renderFault(faultState, body.fault);
        else watchStatus.textContent = body?.error || "Не удалось переключить поломку";
      })
      .finally(() => {
        faultApply.disabled = false;
      });
  });

  watchAsk.addEventListener("click", () => {
    watchAsk.disabled = true;
    watchStatus.textContent = "Смотрю метрики...";
    void fetch("/api/observer/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: watchQuestion.value, window: watchWindow.value }),
    })
      .then((response) => response.json())
      .then((body) => {
        if (!body?.ok) {
          watchStatus.textContent = body?.error || "Наблюдатель не ответил";
          return;
        }
        renderAnswer(watchAnswer, String(body.answer || ""), Array.isArray(body.tools) ? body.tools : []);
        watchStatus.textContent = body.note ? String(body.note) : "";
        return refreshWatch();
      })
      .finally(() => {
        watchAsk.disabled = false;
      });
  });
}
