import type { KnowledgeChunk } from "./knowledge.js";

const STOP = new Set([
  "это", "как", "для", "или", "что", "все", "уже", "ещё", "еще", "его", "ее", "её",
  "их", "она", "они", "мне", "меня", "мой", "моя", "мои", "наш", "вам", "вас",
  "при", "над", "под", "без", "про", "если", "когда", "где", "кто", "чем",
  "чтобы", "надо", "нужно", "можно", "только", "тоже", "также", "есть", "нет",
  "был", "была", "были", "быть", "этот", "эта", "эти", "тот", "так", "вот",
  "него", "неё", "нее", "ним", "них", "тебя", "тебе", "себя", "свой", "свои",
]);

export interface Hit extends KnowledgeChunk {
  score: number;
}

export function retrieve(query: string, chunks: KnowledgeChunk[], limit = 3): Hit[] {
  const queryTokens = unique(tokenize(query));
  if (!queryTokens.length) return [];
  const hits: Hit[] = [];
  for (const chunk of chunks) {
    const titleTokens = tokenize(chunk.title);
    const bag = new Set([...titleTokens, ...tokenize(chunk.text)]);
    let matched = 0;
    let weight = 0;
    for (const token of queryTokens) {
      if (!bag.has(token)) continue;
      matched += 1;
      weight += token.length >= 6 ? 3 : token.length >= 4 ? 2 : 1;
      if (titleTokens.includes(token)) weight += 1;
    }
    if (matched === 0) continue;
    const long = queryTokens.some((token) => token.length >= 5 && bag.has(token));
    if (matched < 2 && !long) continue;
    hits.push({ ...chunk, score: Number((weight / queryTokens.length).toFixed(3)) });
  }
  hits.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id, "ru"));
  return hits.slice(0, Math.max(1, limit));
}

export function tokenize(text: string): string[] {
  return text
    .toLowerCase()
    .replace(/ё/g, "е")
    .split(/[^a-zа-я0-9-]+/i)
    .map((token) => token.trim())
    .filter((token) => token.length >= 3 && !STOP.has(token));
}

function unique(tokens: string[]): string[] {
  return [...new Set(tokens)];
}
