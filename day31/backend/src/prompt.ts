import type { BriefRequest } from "@day31/shared";

export const SYSTEM_PROMPT = [
  "Ты помощник фотографа. По идее съёмки составь бриф.",
  "Ответь одним JSON-объектом, без markdown и без текста вокруг.",
  "Весь текст на русском.",
  "Поля:",
  "summary: одно предложение, о чём съёмка.",
  "lighting: как поставить свет, два-четыре предложения.",
  "location: где снимать и что важно на месте, два-четыре предложения.",
  "shots: массив из 4, 5 или 6 кадров.",
  "У каждого кадра поля title, framing и note.",
  "title: короткое название кадра.",
  "framing: крупность и ракурс.",
  "note: что важно успеть в этом кадре.",
  "Не указывай цены и бренды камер.",
  'Форма: {"summary":"...","lighting":"...","location":"...","shots":[{"title":"...","framing":"...","note":"..."}]}',
].join("\n");

export function userPrompt(request: BriefRequest): string {
  const lines = [`Идея: ${request.idea}`];
  if (request.mood) lines.push(`Настроение: ${request.mood}`);
  if (request.people !== undefined) lines.push(`Людей в кадре: ${request.people}`);
  return lines.join("\n");
}
