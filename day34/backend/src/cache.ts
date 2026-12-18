import type { AskSuccess } from "@day34/shared";

interface Entry {
  value: AskSuccess;
  expires: number;
}

export function normalizeQuestion(text: string): string {
  return text
    .toLowerCase()
    .replace(/ё/g, "е")
    .replace(/[^a-zа-я0-9\s]+/gi, " ")
    .replace(/\s+/g, " ")
    .trim();
}

export function cacheKey(message: string, revision: number): string {
  return `${revision}\n${normalizeQuestion(message)}`;
}

export class ReplyCache {
  private readonly map = new Map<string, Entry>();
  hits = 0;
  misses = 0;

  constructor(
    private readonly maxEntries: number,
    private readonly ttlMs: number,
  ) {}

  get size(): number {
    return this.map.size;
  }

  get(key: string, now = Date.now()): AskSuccess | null {
    const row = this.map.get(key);
    if (!row || row.expires <= now) {
      if (row) this.map.delete(key);
      this.misses += 1;
      return null;
    }
    this.map.delete(key);
    this.map.set(key, row);
    this.hits += 1;
    return structuredClone(row.value);
  }

  set(key: string, value: AskSuccess, now = Date.now()): void {
    if (this.map.has(key)) this.map.delete(key);
    this.map.set(key, { value: structuredClone(value), expires: now + this.ttlMs });
    while (this.map.size > this.maxEntries) {
      const oldest = this.map.keys().next().value;
      if (oldest === undefined) break;
      this.map.delete(oldest);
    }
  }

  clear(): void {
    this.map.clear();
  }
}
