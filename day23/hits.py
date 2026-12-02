"""Обёртка чанка с баллами векторного, лексического и объединённого поиска."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Sequence


@dataclass(frozen=True)
class RankedHit:
    chunk_id: str
    source: str
    title: str
    file: str
    section: str
    strategy: str
    start: int
    end: int
    char_length: int
    kind: str
    text: str
    score: float
    vector_score: float | None = None
    lexical_score: float | None = None
    rrf_score: float | None = None
    origins: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self, preview: int = 400) -> dict[str, Any]:
        payload = asdict(self)
        payload["preview"] = self.text[:preview]
        payload["origins"] = list(self.origins)
        if self.vector_score is not None:
            payload["vector_score"] = round(float(self.vector_score), 4)
        if self.lexical_score is not None:
            payload["lexical_score"] = round(float(self.lexical_score), 4)
        if self.rrf_score is not None:
            payload["rrf_score"] = round(float(self.rrf_score), 6)
        payload["score"] = round(float(self.score), 4)
        return payload


def hit_field(hit: Any, name: str, default: Any = "") -> Any:
    if isinstance(hit, dict):
        value = hit.get(name, default)
    else:
        value = getattr(hit, name, default)
    return default if value is None else value


def ranked_from_any(hit: Any, **overrides: Any) -> RankedHit:
    origins = overrides.get("origins")
    if origins is None:
        raw = hit_field(hit, "origins", ())
        origins = tuple(raw) if raw else ()
    elif not isinstance(origins, tuple):
        origins = tuple(origins)
    text = str(hit_field(hit, "text") or hit_field(hit, "preview") or "")
    char_length = hit_field(hit, "char_length", None)
    if char_length in (None, ""):
        char_length = len(text)
    return RankedHit(
        chunk_id=str(hit_field(hit, "chunk_id")),
        source=str(hit_field(hit, "source")),
        title=str(hit_field(hit, "title")),
        file=str(hit_field(hit, "file")),
        section=str(hit_field(hit, "section")),
        strategy=str(hit_field(hit, "strategy")),
        start=int(hit_field(hit, "start", 0) or 0),
        end=int(hit_field(hit, "end", 0) or 0),
        char_length=int(char_length),
        kind=str(hit_field(hit, "kind")),
        text=text,
        score=float(overrides.get("score", hit_field(hit, "score", 0.0) or 0.0)),
        vector_score=_optional_float(overrides.get("vector_score", hit_field(hit, "vector_score", None))),
        lexical_score=_optional_float(overrides.get("lexical_score", hit_field(hit, "lexical_score", None))),
        rrf_score=_optional_float(overrides.get("rrf_score", hit_field(hit, "rrf_score", None))),
        origins=origins,
    )


def replace_hit(hit: RankedHit, **changes: Any) -> RankedHit:
    data = asdict(hit)
    data.update(changes)
    if "origins" in data and not isinstance(data["origins"], tuple):
        data["origins"] = tuple(data["origins"])
    return RankedHit(**data)


def merge_hits(left: RankedHit, right: RankedHit) -> RankedHit:
    origins = tuple(dict.fromkeys([*left.origins, *right.origins]))
    return replace_hit(
        left,
        score=max(left.score, right.score),
        vector_score=_first_number(left.vector_score, right.vector_score),
        lexical_score=_first_number(left.lexical_score, right.lexical_score),
        rrf_score=_first_number(left.rrf_score, right.rrf_score),
        origins=origins,
        text=left.text or right.text,
    )


def slim_hits(hits: Sequence[Any], preview: int = 280) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for hit in hits:
        ranked = ranked_from_any(hit) if not isinstance(hit, RankedHit) else hit
        payload = ranked.as_dict(preview=preview)
        payload.pop("text", None)
        rows.append(payload)
    return rows


def _optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return float(value)


def _first_number(left: float | None, right: float | None) -> float | None:
    if left is not None:
        return left
    return right


def ensure_ranked(hits: Iterable[Any]) -> list[RankedHit]:
    return [hit if isinstance(hit, RankedHit) else ranked_from_any(hit) for hit in hits]
