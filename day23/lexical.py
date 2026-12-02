"""Лексический поиск BM25 на чистом Python, без внешних пакетов."""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Sequence

from settings import BM25_B, BM25_K1, LEXICAL_K

# Идентификаторы вроде __empty__, notes-pipeline, gemma-4-31b-it:free, 97.5.
TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9_]+(?:[-.:][A-Za-zА-Яа-яЁё0-9_]+)*")
CYRILLIC_RE = re.compile(r"^[а-яё]+$")
# Длинные окончания раньше коротких. Только для кириллицы длиной >= 5.
RU_SUFFIXES = (
    "ами",
    "ями",
    "ыми",
    "ими",
    "ого",
    "его",
    "ому",
    "ему",
    "ах",
    "ях",
    "ам",
    "ям",
    "ов",
    "ев",
    "ою",
    "ею",
    "ую",
    "юю",
    "ая",
    "яя",
    "ое",
    "ее",
    "ие",
    "ые",
    "ый",
    "ий",
    "ой",
    "ей",
    "ом",
    "ем",
    "ию",
    "ии",
    "ия",
    "ы",
    "и",
    "а",
    "я",
    "у",
    "ю",
    "о",
    "е",
)


def stem_russian(token: str) -> str:
    """Грубая нормализация словоформ: пустого/пустой → пуст, маркерами → маркер."""
    if not CYRILLIC_RE.match(token) or len(token) < 5:
        return token
    for suffix in RU_SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: len(token) - len(suffix)]
    return token


def _expand_token(token: str) -> list[str]:
    parts = [token]
    if token.startswith("__") and token.endswith("__") and len(token) > 4:
        inner = token.strip("_")
        if inner:
            parts.append(inner)
    if "-" in token or ":" in token:
        for piece in re.split(r"[-:]", token):
            if len(piece) >= 3 and piece not in parts:
                parts.append(piece)
    expanded: list[str] = []
    seen: set[str] = set()
    for part in parts:
        if part not in seen:
            expanded.append(part)
            seen.add(part)
        stemmed = stem_russian(part)
        if stemmed not in seen:
            expanded.append(stemmed)
            seen.add(stemmed)
    return expanded


def tokenize(text: str) -> list[str]:
    if not text:
        return []
    tokens: list[str] = []
    for raw in TOKEN_RE.findall(text):
        tokens.extend(_expand_token(raw.lower()))
    return tokens


def identifier_tokens(text: str) -> list[str]:
    """Токены, похожие на имя функции, код ошибки, маркер или номер версии."""
    special: list[str] = []
    seen: set[str] = set()
    for raw in TOKEN_RE.findall(text or ""):
        token = raw.lower()
        is_ident = (
            "_" in token
            or any(char.isdigit() for char in token)
            or "-" in token
            or ":" in token
            or token.startswith("__")
        )
        if not is_ident:
            continue
        for item in _expand_token(token):
            if item not in seen:
                special.append(item)
                seen.add(item)
    return special


@dataclass(frozen=True)
class BM25Hit:
    doc_id: str
    score: float
    text: str


class BM25Index:
    """Окапи BM25 по заранее токенизированному корпусу чанков."""

    def __init__(
        self,
        documents: Sequence[tuple[str, str]],
        *,
        k1: float = BM25_K1,
        b: float = BM25_B,
    ) -> None:
        if k1 <= 0:
            raise ValueError("k1 должен быть > 0")
        if not 0 <= b <= 1:
            raise ValueError("b должен быть в диапазоне [0, 1]")
        self.k1 = k1
        self.b = b
        self.doc_ids: list[str] = []
        self.texts: list[str] = []
        self._tokens: list[list[str]] = []
        self._tf: list[Counter[str]] = []
        self._df: Counter[str] = Counter()
        for doc_id, text in documents:
            tokens = tokenize(text)
            self.doc_ids.append(doc_id)
            self.texts.append(text)
            self._tokens.append(tokens)
            counts = Counter(tokens)
            self._tf.append(counts)
            self._df.update(counts.keys())
        self.size = len(self.doc_ids)
        total_len = sum(len(tokens) for tokens in self._tokens)
        self.avgdl = (total_len / self.size) if self.size else 0.0
        self._idf: dict[str, float] = {
            term: math.log(1.0 + (self.size - df + 0.5) / (df + 0.5))
            for term, df in self._df.items()
        }
        self._by_id = {doc_id: index for index, doc_id in enumerate(self.doc_ids)}

    @classmethod
    def from_chunks(cls, chunks: Iterable[object], **kwargs: float) -> "BM25Index":
        documents: list[tuple[str, str]] = []
        for chunk in chunks:
            doc_id = str(getattr(chunk, "chunk_id", "") or "")
            text = str(getattr(chunk, "text", "") or "")
            documents.append((doc_id, text))
        return cls(documents, **kwargs)

    def idf(self, term: str) -> float:
        if term in self._idf:
            return self._idf[term]
        if self.size == 0:
            return 0.0
        return math.log(1.0 + (self.size + 0.5) / 0.5)

    def score_document(self, query_tokens: Sequence[str], index: int) -> float:
        length = len(self._tokens[index])
        denom_norm = self.k1 * (1.0 - self.b + self.b * (length / self.avgdl if self.avgdl else 0.0))
        total = 0.0
        tf = self._tf[index]
        for term in query_tokens:
            freq = tf.get(term, 0)
            if not freq:
                continue
            total += self.idf(term) * (freq * (self.k1 + 1.0)) / (freq + denom_norm)
        return total

    def search(self, query: str, k: int = LEXICAL_K) -> list[BM25Hit]:
        if k < 1:
            raise ValueError("k должен быть >= 1")
        tokens = tokenize(query)
        if not tokens or self.size == 0:
            return []
        scored: list[tuple[float, int]] = []
        for index in range(self.size):
            score = self.score_document(tokens, index)
            if score > 0:
                scored.append((score, index))
        scored.sort(key=lambda item: item[0], reverse=True)
        hits: list[BM25Hit] = []
        for score, index in scored[:k]:
            hits.append(BM25Hit(self.doc_ids[index], score, self.texts[index]))
        return hits
