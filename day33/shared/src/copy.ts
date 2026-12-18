import type { Brief, PendingChange } from "./types.js";

export const CONFIRM_BUTTON = "Подтвердить";
export const REJECT_BUTTON = "Отменить";

export function describePending(pending: PendingChange): string {
  const lines = [pending.summary];
  const preview = pending.preview;
  if (preview.title) lines.push(`Название: ${preview.title}`);
  if (preview.idea) lines.push(`Идея: ${preview.idea}`);
  if (preview.mood) lines.push(`Настроение: ${preview.mood}`);
  if (preview.people !== undefined) lines.push(`Людей: ${preview.people}`);
  if (preview.lighting) lines.push(`Свет: ${preview.lighting}`);
  if (preview.location) lines.push(`Локация: ${preview.location}`);
  if (preview.status) lines.push(`Статус: ${preview.status}`);
  if (preview.shots?.length) {
    lines.push(`Кадры: ${preview.shots.map((shot) => shot.title).join(", ")}`);
  }
  lines.push("Пока вы не подтвердите, список брифов не изменится.");
  return lines.join("\n");
}

export function formatBrief(brief: Brief): string {
  const people = brief.people === 1 ? "1 человек" : `${brief.people} чел.`;
  return `${brief.title} · ${brief.status} · ${people} · ${brief.location || "локация не указана"}`;
}
