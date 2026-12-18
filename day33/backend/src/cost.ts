export interface TokenUsage {
  promptTokens: number;
  completionTokens: number;
  totalTokens: number;
  estimated: boolean;
}

export interface Pricing {
  inputUsdPerMillion: number;
  outputUsdPerMillion: number;
}

export function estimateTokens(text: string): number {
  if (!text) return 0;
  return Math.max(1, Math.ceil(text.length / 4));
}

export function tokensFromUsage(usage: unknown, promptText: string, completionText: string): TokenUsage {
  if (usage && typeof usage === "object") {
    const record = usage as Record<string, unknown>;
    const prompt = finiteCount(record.prompt_tokens);
    const completion = finiteCount(record.completion_tokens);
    if (prompt !== null || completion !== null) {
      const promptTokens = prompt ?? 0;
      const completionTokens = completion ?? 0;
      const totalRaw = finiteCount(record.total_tokens);
      return {
        promptTokens,
        completionTokens,
        totalTokens: totalRaw ?? promptTokens + completionTokens,
        estimated: false,
      };
    }
  }
  const promptTokens = estimateTokens(promptText);
  const completionTokens = estimateTokens(completionText);
  return {
    promptTokens,
    completionTokens,
    totalTokens: promptTokens + completionTokens,
    estimated: true,
  };
}

export function costUsd(pricing: Pricing, usage: Pick<TokenUsage, "promptTokens" | "completionTokens">): number {
  const value = (usage.promptTokens * pricing.inputUsdPerMillion + usage.completionTokens * pricing.outputUsdPerMillion) / 1_000_000;
  if (!Number.isFinite(value) || value < 0) return 0;
  return roundMoney(value);
}

export function roundMoney(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.round(value * 1e8) / 1e8;
}

function finiteCount(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value) || value < 0) return null;
  return Math.round(value);
}
