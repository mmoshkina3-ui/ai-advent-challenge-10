export interface LimitDecision {
  ok: true;
}

export interface LimitBlock {
  ok: false;
  retryAfter: number;
  window: "minute" | "day";
  limit: number;
}

export class RateLimiter {
  private readonly hits = new Map<string, number[]>();

  constructor(
    private perMinute: number,
    private perDay: number,
  ) {}

  setLimits(perMinute: number, perDay: number): void {
    if (perMinute > 0) this.perMinute = perMinute;
    if (perDay > 0) this.perDay = perDay;
  }

  snapshot(): { perMinute: number; perDay: number } {
    return { perMinute: this.perMinute, perDay: this.perDay };
  }

  check(userId: string, now = Date.now()): LimitDecision | LimitBlock {
    const key = userId.trim() || "anonymous";
    const stamps = (this.hits.get(key) ?? []).filter((ts) => now - ts < 86_400_000);
    const minute = stamps.filter((ts) => now - ts < 60_000);
    if (minute.length >= this.perMinute) {
      this.hits.set(key, stamps);
      const oldest = minute[0] ?? now;
      return { ok: false, retryAfter: retryAfter(now, oldest, 60_000), window: "minute", limit: this.perMinute };
    }
    if (stamps.length >= this.perDay) {
      this.hits.set(key, stamps);
      const oldest = stamps[0] ?? now;
      return { ok: false, retryAfter: retryAfter(now, oldest, 86_400_000), window: "day", limit: this.perDay };
    }
    stamps.push(now);
    this.hits.set(key, stamps);
    return { ok: true };
  }
}

function retryAfter(now: number, oldest: number, windowMs: number): number {
  return Math.max(1, Math.ceil((windowMs - (now - oldest)) / 1000));
}
