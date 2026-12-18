import type { CostProfile } from "./config.js";

export type ModelTier = "cheap" | "primary";

const WRITE = /(созда(й|ть)|измени|обнови|сохран|поменя|добав(ь|ить)|удал(и|ить)|перевед|сделай|поставь статус|новый бриф|запиши)/i;
const CREATIVE = /(придумай|сочини|сценари|раскадр|креатив|напиши иде|несколько вариант|режисс|вызывн|схем[аеуы]\s+свет)/i;
const MULTISTEP = /сначала[\s\S]{0,120}(потом|затем)|по шагам|несколько шаг/i;

export function classifyTier(message: string, profile: CostProfile): ModelTier {
  if (profile === "baseline") return "primary";
  if (WRITE.test(message) || CREATIVE.test(message) || MULTISTEP.test(message)) return "primary";
  return "cheap";
}

export function isCacheableQuestion(message: string, profile: CostProfile): boolean {
  if (profile !== "optimized") return false;
  if (WRITE.test(message) || CREATIVE.test(message)) return false;
  return true;
}
