import { parsePlanJson, type BriefErrorCode, type BriefPlan, type BriefRequest } from "@day31/shared";
import type { AppConfig } from "./config.js";
import { completeChat, scrubSecret, UpstreamError } from "./deepseek.js";
import { SYSTEM_PROMPT, userPrompt } from "./prompt.js";

export type ServiceResult =
  | { ok: true; status: 200; model: string; plan: BriefPlan }
  | { ok: false; status: number; code: BriefErrorCode; error: string };

export async function makeBrief(request: BriefRequest, config: AppConfig, fetchImpl?: typeof fetch): Promise<ServiceResult> {
  if (!config.apiKey) {
    return { ok: false, status: 503, code: "no_key", error: "На сервере не задан ключ модели" };
  }
  try {
    const completion = await completeChat({
      apiKey: config.apiKey,
      model: config.model,
      url: config.apiUrl,
      temperature: config.temperature,
      maxTokens: config.maxTokens,
      timeoutMs: config.timeoutMs,
      fetchImpl,
      messages: [
        { role: "system", content: SYSTEM_PROMPT },
        { role: "user", content: userPrompt(request) },
      ],
    });
    const parsed = parsePlanJson(completion.content);
    if (!parsed.ok) {
      return {
        ok: false,
        status: 502,
        code: "bad_model_json",
        error: `Модель вернула бриф не по формату: ${parsed.error}`,
      };
    }
    return {
      ok: true,
      status: 200,
      model: completion.model || config.model,
      plan: scrubPlan(parsed.plan, config.apiKey),
    };
  } catch (error) {
    if (error instanceof UpstreamError) {
      return { ok: false, status: 502, code: "upstream", error: error.message };
    }
    return { ok: false, status: 502, code: "upstream", error: "Не удалось получить бриф" };
  }
}

function scrubPlan(plan: BriefPlan, secret: string): BriefPlan {
  const clean = (value: string) => scrubSecret(value, secret);
  return {
    summary: clean(plan.summary),
    lighting: clean(plan.lighting),
    location: clean(plan.location),
    shots: plan.shots.map((shot) => ({
      title: clean(shot.title),
      framing: clean(shot.framing),
      note: clean(shot.note),
    })),
  };
}
