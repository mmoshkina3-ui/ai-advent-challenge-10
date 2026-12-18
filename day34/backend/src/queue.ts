export class QueueRejected extends Error {
  retryAfter: number;
  reason: "full" | "timeout";

  constructor(reason: "full" | "timeout", retryAfter: number) {
    super(reason === "full" ? "Очередь модели переполнена" : "Ожидание в очереди модели истекло");
    this.name = "QueueRejected";
    this.reason = reason;
    this.retryAfter = retryAfter;
  }
}

interface Waiter {
  resolve: (waitMs: number) => void;
  reject: (error: QueueRejected) => void;
  timer: NodeJS.Timeout;
  started: number;
}

export class LlmQueue {
  private inFlight = 0;
  private readonly waiters: Waiter[] = [];
  rejected = 0;
  lastWaitMs = 0;

  constructor(
    private readonly maxConcurrent: number,
    private readonly maxQueue: number,
    private readonly timeoutMs: number,
  ) {}

  get depth(): number {
    return this.waiters.length;
  }

  get active(): number {
    return this.inFlight;
  }

  async run<T>(job: () => Promise<T>): Promise<{ value: T; waitMs: number }> {
    const waitMs = await this.acquire();
    this.lastWaitMs = waitMs;
    try {
      const value = await job();
      return { value, waitMs };
    } finally {
      this.release();
    }
  }

  private acquire(): Promise<number> {
    if (this.inFlight < this.maxConcurrent) {
      this.inFlight += 1;
      return Promise.resolve(0);
    }
    if (this.waiters.length >= this.maxQueue) {
      this.rejected += 1;
      return Promise.reject(new QueueRejected("full", Math.max(1, Math.ceil(this.timeoutMs / 1000))));
    }
    const started = Date.now();
    return new Promise((resolve, reject) => {
      const waiter: Waiter = {
        started,
        resolve,
        reject,
        timer: setTimeout(() => {
          const index = this.waiters.indexOf(waiter);
          if (index >= 0) this.waiters.splice(index, 1);
          this.rejected += 1;
          reject(new QueueRejected("timeout", Math.max(1, Math.ceil(this.timeoutMs / 1000))));
        }, this.timeoutMs),
      };
      this.waiters.push(waiter);
    });
  }

  private release(): void {
    this.inFlight = Math.max(0, this.inFlight - 1);
    const next = this.waiters.shift();
    if (!next) return;
    clearTimeout(next.timer);
    this.inFlight += 1;
    next.resolve(Date.now() - next.started);
  }
}
