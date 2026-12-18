export interface ReliabilitySnapshot {
  profile?: string;
  cache?: { enabled?: boolean; size?: number; hits?: number; misses?: number; hitRate?: number };
  queue?: { depth?: number; inFlight?: number; rejected?: number; maxConcurrent?: number; maxSize?: number };
  limits?: { perMinute?: number; perDay?: number; budgetUsdDaily?: number; spendTodayUsd?: number; budgetBlocked?: number };
  circuit?: { state?: string };
  fault?: { mode?: string };
}

export function renderReliability(node: HTMLElement, data: ReliabilitySnapshot): void {
  node.replaceChildren();
  const text = document.createElement("p");
  text.dataset.field = "reliability";
  const hits = data.cache?.hits ?? 0;
  const misses = data.cache?.misses ?? 0;
  const rate = data.cache?.hitRate ?? (hits + misses ? hits / (hits + misses) : 0);
  text.textContent = [
    `Профиль: ${data.profile || "optimized"}`,
    `Кэш: ${data.cache?.enabled === false ? "выключен" : "включен"}`,
    `Попаданий: ${hits}`,
    `Промахов: ${misses}`,
    `Доля попаданий: ${(rate * 100).toFixed(1)}%`,
    `Записей в кэше: ${data.cache?.size ?? 0}`,
    `Очередь: ${data.queue?.depth ?? 0}`,
    `Сейчас в модели: ${data.queue?.inFlight ?? 0}`,
    `Отклонено очередью: ${data.queue?.rejected ?? 0}`,
    `Лимит в минуту: ${data.limits?.perMinute ?? 0}`,
    `Лимит в сутки: ${data.limits?.perDay ?? 0}`,
    `Бюджет USD: ${data.limits?.budgetUsdDaily ?? 0}`,
    `Расход сегодня: ${data.limits?.spendTodayUsd ?? 0}`,
    `Остановлено бюджетом: ${data.limits?.budgetBlocked ?? 0}`,
    `Circuit: ${data.circuit?.state || "closed"}`,
    `Поломка: ${data.fault?.mode || "none"}`,
  ].join(". ");
  node.append(text);
}

export function renderSavings(node: HTMLElement, report: {
  live?: boolean;
  note?: string;
  baseline?: { promptTokens?: number; costUsd?: number; cacheHitRate?: number };
  optimized?: { promptTokens?: number; costUsd?: number; cacheHitRate?: number };
  savings?: { promptTokens?: number; costUsd?: number };
}): void {
  node.replaceChildren();
  const text = document.createElement("p");
  text.dataset.field = "savings";
  text.textContent = [
    report.note || "Локальное сравнение.",
    `baseline prompt ${report.baseline?.promptTokens ?? 0}`,
    `optimized prompt ${report.optimized?.promptTokens ?? 0}`,
    `экономия токенов ${report.savings?.promptTokens ?? 0}`,
    `baseline USD ${report.baseline?.costUsd ?? 0}`,
    `optimized USD ${report.optimized?.costUsd ?? 0}`,
    `экономия USD ${report.savings?.costUsd ?? 0}`,
    `cache hit optimized ${report.optimized?.cacheHitRate ?? 0}`,
    report.live ? "живой прогон" : "локальная заглушка",
  ].join(". ");
  node.append(text);
}
