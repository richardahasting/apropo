"""Keyword search over the generated map."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .model import Symbol

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
def stem(word: str) -> str:
    """A deliberately small stemmer: enough that format/formats/formatter/formatting meet."""
    w = word.lower()
    if len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        w = w[:-3] + "y"
    elif w.endswith(("sses", "xes", "zes", "ches", "shes")):
        w = w[:-2]
    elif w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    for suf in ("ing", "er", "ed"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[: -len(suf)]
            break
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsz":
        w = w[:-1]
    return w


def tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    return {stem(t) for t in _WORD.findall(text)}


@dataclass
class Hit:
    score: float
    symbol: Symbol
    member_index: int | None = None

    @property
    def title(self) -> str:
        if self.member_index is None:
            return f"{self.symbol.kind} {self.symbol.name}"
        m = self.symbol.members[self.member_index]
        return f"{self.symbol.name}.{m.signature}"

    @property
    def location(self) -> str:
        line = self.symbol.line if self.member_index is None else self.symbol.members[self.member_index].line
        return f"{self.symbol.path}:{line}"

    @property
    def summary(self) -> str | None:
        if self.member_index is None:
            return self.symbol.summary
        return self.symbol.members[self.member_index].summary


def _score(terms: list[str], raw_terms: list[str], name: str, summary: str | None, context: str) -> float:
    name_tokens = tokens(name)
    summary_tokens = tokens(summary)
    context_tokens = tokens(context)
    name_lower = name.lower()
    score = 0.0
    matched_in_name = 0
    for term, raw in zip(terms, raw_terms):
        if term in name_tokens:
            score += 3
            matched_in_name += 1
        elif raw in name_lower:
            score += 2
            matched_in_name += 1
        if term in summary_tokens:
            score += 1
        if term in context_tokens:
            score += 0.5
    if score and matched_in_name == len(terms) and len(terms) > 1:
        score += 2
    return score


def load_symbols(map_dir: Path) -> list[Symbol]:
    data = json.loads((map_dir / "codemap.json").read_text(encoding="utf-8"))
    return [Symbol.from_dict(s) for mod in data["modules"].values() for s in mod["symbols"]]


def search(symbols: list[Symbol], query: str, limit: int = 10) -> list[Hit]:
    raw_terms = [t.lower() for t in _WORD.findall(query)] or [query.lower()]
    terms = [stem(t) for t in raw_terms]
    hits: list[Hit] = []
    for s in symbols:
        score = _score(terms, raw_terms, s.name, s.summary, s.module)
        if score > 0:
            hits.append(Hit(score + 0.25, s))  # small preference for types over members
        for i, m in enumerate(s.members):
            mscore = _score(terms, raw_terms, m.name, m.summary, s.name)
            if mscore > 0:
                hits.append(Hit(mscore, s, i))
    hits.sort(key=lambda h: (-h.score, h.title.lower()))
    return hits[:limit]
