export type CircuitState = "closed" | "open" | "half_open";

export class CircuitBreaker {
  private failures = 0;
  private openedAt = 0;
  state: CircuitState = "closed";

  constructor(
    private readonly threshold: number,
    private readonly cooldownMs: number,
  ) {}

  snapshot(): { state: CircuitState; failures: number; threshold: number; cooldownMs: number } {
    return { state: this.state, failures: this.failures, threshold: this.threshold, cooldownMs: this.cooldownMs };
  }

  isOpen(now = Date.now()): boolean {
    if (this.state !== "open") return false;
    if (now - this.openedAt >= this.cooldownMs) {
      this.state = "half_open";
      return false;
    }
    return true;
  }

  success(): void {
    this.failures = 0;
    this.state = "closed";
  }

  failure(now = Date.now()): void {
    this.failures += 1;
    if (this.state === "half_open" || this.failures >= this.threshold) {
      this.state = "open";
      this.openedAt = now;
    }
  }
}
