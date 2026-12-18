import { ReplyCache } from "./cache.js";
import { CircuitBreaker } from "./breaker.js";
import type { AppConfig, CostProfile } from "./config.js";
import { RateLimiter } from "./limiter.js";
import { LlmQueue } from "./queue.js";

export class RuntimeControls {
  profile: CostProfile;

  constructor(profile: CostProfile) {
    this.profile = profile;
  }
}

export class ReliabilityStats {
  rateLimited = 0;
  budgetBlocked = 0;
  degraded = 0;
  tierCheap = 0;
  tierPrimary = 0;

  noteTier(tier: "cheap" | "primary" | undefined): void {
    if (tier === "cheap") this.tierCheap += 1;
    if (tier === "primary") this.tierPrimary += 1;
  }
}

export interface Hub {
  cache: ReplyCache;
  limiter: RateLimiter;
  breaker: CircuitBreaker;
  queue: LlmQueue;
  stats: ReliabilityStats;
  controls: RuntimeControls;
  renderMetrics(): string;
}

export function createHub(config: AppConfig): Hub {
  const cache = new ReplyCache(config.cacheMaxEntries, config.cacheTtlMs);
  const limiter = new RateLimiter(config.userRatePerMin, config.userRatePerDay);
  const breaker = new CircuitBreaker(config.circuitThreshold, config.circuitCooldownMs);
  const queue = new LlmQueue(config.maxConcurrentLlm, config.maxQueueSize, config.queueTimeoutMs);
  const stats = new ReliabilityStats();
  const controls = new RuntimeControls(config.profile);
  return {
    cache,
    limiter,
    breaker,
    queue,
    stats,
    controls,
    renderMetrics() {
      return renderReliabilityMetrics(cache, stats, queue);
    },
  };
}

function renderReliabilityMetrics(cache: ReplyCache, stats: ReliabilityStats, queue: LlmQueue): string {
  const lines: string[] = [];
  pair(lines, "day35_cache_hits_total", "cache_hits_total", "Попадания в кэш ответов", cache.hits);
  pair(lines, "day35_cache_misses_total", "cache_misses_total", "Промахи кэша ответов", cache.misses);
  pair(lines, "day35_rate_limited_total", "rate_limited_total", "Запросы, остановленные лимитом пользователя", stats.rateLimited);
  pair(lines, "day35_budget_blocked_total", "budget_blocked_total", "Запросы, остановленные дневным бюджетом", stats.budgetBlocked);
  pair(lines, "day35_degraded_responses_total", "degraded_responses_total", "Ответы в резервном режиме без модели", stats.degraded);
  pair(lines, "day35_queue_rejected_total", "queue_rejected_total", "Запросы, которым не хватило места в очереди", queue.rejected);
  gaugePair(lines, "day35_queue_depth", "queue_depth", "Длина очереди к модели", queue.depth);
  gaugePair(lines, "day35_queue_in_flight", "queue_in_flight", "Запросы, которые сейчас выполняют модель", queue.active);
  gaugePair(lines, "day35_queue_wait_ms", "queue_wait_ms", "Последнее ожидание в очереди, миллисекунды", queue.lastWaitMs);
  tier(lines, "day35_model_tier_requests_total", stats);
  tier(lines, "model_tier_requests_total", stats);
  return lines.join("\n");
}

function pair(lines: string[], prefixed: string, plain: string, help: string, value: number): void {
  counter(lines, prefixed, help, value);
  counter(lines, plain, help, value);
}

function gaugePair(lines: string[], prefixed: string, plain: string, help: string, value: number): void {
  gauge(lines, prefixed, help, value);
  gauge(lines, plain, help, value);
}

function counter(lines: string[], name: string, help: string, value: number): void {
  lines.push(`# HELP ${name} ${help}`);
  lines.push(`# TYPE ${name} counter`);
  lines.push(`${name} ${formatNumber(value)}`);
}

function gauge(lines: string[], name: string, help: string, value: number): void {
  lines.push(`# HELP ${name} ${help}`);
  lines.push(`# TYPE ${name} gauge`);
  lines.push(`${name} ${formatNumber(value)}`);
}

function tier(lines: string[], name: string, stats: ReliabilityStats): void {
  lines.push(`# HELP ${name} Запросы по тарифу модели`);
  lines.push(`# TYPE ${name} counter`);
  lines.push(`${name}{tier="cheap"} ${stats.tierCheap}`);
  lines.push(`${name}{tier="primary"} ${stats.tierPrimary}`);
}

function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return "0";
  return String(Math.round(value * 1e8) / 1e8);
}
