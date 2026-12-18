import type { PendingChange, ToolTraceItem } from "@day33/shared";

export const PROBLEM_MARKERS = [
  "не найден",
  "ошиб",
  "не удал",
  "недоступ",
  "нет такого",
  "не существует",
  "отказал",
  "пробле",
  "не создан",
  "не подготов",
  "не хватает",
];

export function mentionsProblem(text: string, summaries: string[] = []): boolean {
  const low = text.toLowerCase();
  if (PROBLEM_MARKERS.some((marker) => low.includes(marker))) return true;
  return summaries.some((summary) => {
    const piece = summary.trim().slice(0, 24).toLowerCase();
    return piece.length >= 8 && low.includes(piece);
  });
}

export function asksClarification(text: string): boolean {
  const low = text.toLowerCase();
  if (/[?？]/.test(text)) return true;
  return /уточн|не хватает|какую|какой|какое|какая|какие|названи|идею|идея|что именно|что изменить|какой бриф/.test(low);
}

export function visibleReply(content: string, trace: ToolTraceItem[], pending: PendingChange | null): string {
  const text = content.trim();
  const failed = trace.filter((item) => !item.ok);
  if (!text) {
    if (pending) return `Изменение не записано. ${pending.summary} Нажмите «Подтвердить» или «Отменить».`;
    if (failed.length) {
      return `Инструмент сообщил о проблеме: ${failed.map((item) => item.summary).join(" ")} Данные вместо этого я не подставляю.`;
    }
    if (trace.length) return trace.map((item) => item.summary).join(" ");
    return "Уточните, пожалуйста, что сделать: найти бриф, посчитать, создать или изменить.";
  }
  let reply = text;
  if (failed.length && !mentionsProblem(reply, failed.map((item) => item.summary))) {
    reply = `${reply}\n\nИнструмент сообщил о проблеме: ${failed.map((item) => item.summary).join(" ")} Эти данные я не подставляю.`;
  }
  if (pending && claimsSaved(reply)) {
    reply = `${reply}\n\nЗапись ещё не сделана. ${pending.summary} Нужна кнопка «Подтвердить».`;
  }
  return reply;
}

function claimsSaved(text: string): boolean {
  const low = text.toLowerCase();
  const claims = /сохран|записал|уже создан|бриф готов/.test(low);
  const denies = /не сохран|не запис|не создан|после подтвержд|ждёт подтвержд|ждет подтвержд|не сделан|кнопк/.test(low);
  return claims && !denies;
}
