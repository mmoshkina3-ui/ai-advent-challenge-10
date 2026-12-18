export const FAULT_MODES = ["none", "llm_error", "tool_error", "high_latency"] as const;

export type FaultMode = (typeof FAULT_MODES)[number];

export interface FaultSnapshot {
  mode: FaultMode;
  latencyMs: number;
}

export class FaultControl {
  mode: FaultMode = "none";
  latencyMs: number;

  constructor(latencyMs = 800) {
    this.latencyMs = clampLatency(latencyMs);
  }

  snapshot(): FaultSnapshot {
    return { mode: this.mode, latencyMs: this.latencyMs };
  }

  set(mode: FaultMode, latencyMs?: number): FaultSnapshot {
    this.mode = mode;
    if (latencyMs !== undefined) this.latencyMs = clampLatency(latencyMs);
    return this.snapshot();
  }
}

export function isFaultMode(value: unknown): value is FaultMode {
  return typeof value === "string" && (FAULT_MODES as readonly string[]).includes(value);
}

export function wrapFetch(fetchImpl: typeof fetch, fault: FaultControl | undefined): typeof fetch {
  if (!fault) return fetchImpl;
  return async (input, init) => {
    if (fault.mode === "high_latency" && fault.latencyMs > 0) {
      await delay(fault.latencyMs);
    }
    if (fault.mode === "llm_error") {
      return new Response(JSON.stringify({ error: "fault injection: llm_error" }), {
        status: 503,
        headers: { "Content-Type": "application/json" },
      });
    }
    return fetchImpl(input, init);
  };
}

export function delay(ms: number): Promise<void> {
  if (ms <= 0) return Promise.resolve();
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function clampLatency(value: number): number {
  if (!Number.isFinite(value)) return 0;
  return Math.min(30_000, Math.max(0, Math.round(value)));
}
