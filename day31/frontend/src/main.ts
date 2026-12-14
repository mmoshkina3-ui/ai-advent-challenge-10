import { createBriefClient } from "@day31/shared";
import { runSubmit } from "./run.js";
import "./style.css";

const form = document.querySelector<HTMLFormElement>("#brief-form");
const status = document.querySelector<HTMLElement>("#status");
const result = document.querySelector<HTMLElement>("#result");
const button = document.querySelector<HTMLButtonElement>("#submit");
const banner = document.querySelector<HTMLElement>("#banner");

if (!form || !status || !result || !button || !banner) {
  throw new Error("На странице нет формы брифа");
}

const client = createBriefClient({ baseUrl: "" });

void client.health().then((health) => {
  if (!health.ok) {
    banner.hidden = false;
    banner.textContent = "Сервер не отвечает. Проверьте, что бэкенд запущен.";
    return;
  }
  if (!health.modelConfigured) {
    banner.hidden = false;
    banner.textContent = "На сервере не задан ключ модели. Запрос дойдёт до API, но бриф не соберётся.";
  }
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const data = new FormData(form);
  button.disabled = true;
  void runSubmit({
    client,
    view: result,
    setStatus: (text) => {
      status.textContent = text;
      status.classList.toggle("busy", text === "Собираю бриф...");
    },
    form: {
      idea: String(data.get("idea") ?? ""),
      mood: String(data.get("mood") ?? ""),
      people: String(data.get("people") ?? ""),
    },
  }).finally(() => {
    button.disabled = false;
  });
});
