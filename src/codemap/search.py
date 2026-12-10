"""Keyword search over ``codemap.json``: rank types and members by name and summary.

Every type and every member is a candidate. Identifiers are split into words
(``DateRangeFormatter`` -> date, range, formatter), so a query in plain words
finds camelCase and snake_case names. A query word matches a candidate word
exactly, by a shared stem (check, checks, checking; format, formatter,
formatting), or, weakest, as a prefix of at least four letters ("config" finds
"configuration"). Stems rather than bare prefixes decide the middle tier, so
"check" does not pull in "checklist", which is a different thing.

The score per query word is the best weighted match over the candidate's
fields (name, then summary, then context: the owning type or the module),
times the word's IDF: a word found in few candidates says more than one found
everywhere. This is the general form of Aider's "names defined in many files
count x0.1". Candidates that match only some of the query words are damped by
the square of the fraction matched, so "parse date" prefers things that do
both over things that do either.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from codemap.model import NO_SUMMARY

# Tuning knobs. Name matches dominate: the name is what the author chose to
# call the thing, the summary is supporting evidence.
FIELD_WEIGHTS = {"name": 3.0, "summary": 1.0, "context": 0.5}
EXACT, STEM, PREFIX = 1.0, 0.8, 0.35
MIN_PREFIX = 4  # shorter words never prefix-match ("id" must not match "identity")
MEMBER_FACTOR = 0.85  # a type and a member that match equally: the type first
WHOLE_NAME_BONUS = 2.0  # the query, run together, is exactly the name
MAX_PER_TYPE = 3  # members shown from any one type, so one big class can't flood the list

STOPWORDS = frozenset(
    "a an and are as at be by for from in into is it of on or that the this to with".split()
)

_IDENT_WORDS = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def words(text: str) -> list[str]:
    """Split identifiers and prose into lowercase words: ``parseISODate`` -> parse, iso, date."""
    return [w.lower() for w in _IDENT_WORDS.findall(text)]


def query_words(terms: list[str]) -> list[str]:
    """The distinct words of the query, stopwords dropped unless that would leave nothing."""
    found = list(dict.fromkeys(w for term in terms for w in words(term)))
    kept = [w for w in found if w not in STOPWORDS]
    return kept or found


# Inflections only, longest first. Not a full Porter stemmer: identifiers are
# short, and a stemmer that conflates too much hurts more than it helps here.
_SUFFIXES = ("ings", "ing", "ers", "er", "ions", "ion", "ed", "es", "s")


def stem(word: str) -> str:
    """Crude English stem: parse/parser/parsing -> pars, format/formatter -> format."""
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "ls":
                word = word[:-1]  # formatt(er) -> format
            break
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


class _Field:
    __slots__ = ("tokens", "stems")

    def __init__(self, tokens: set[str]):
        self.tokens = tokens
        self.stems = {stem(t) for t in tokens}


def _quality(term: str, term_stem: str, field: _Field) -> float:
    if term in field.tokens:
        return EXACT
    if term_stem in field.stems:
        return STEM
    if len(term) >= MIN_PREFIX:
        for token in field.tokens:
            if len(token) >= MIN_PREFIX and (token.startswith(term) or term.startswith(token)):
                return PREFIX
    return 0.0


@dataclass
class Hit:
    score: float
    kind: str  # the type's kind, or "member"
    title: str  # "DateRangeFormatter" or "DateRangeFormatter.format(...)"
    path: str
    line: int
    summary: str | None
    owner: str  # the type's path:line:name, for the per-type cap


@dataclass
class _Candidate:
    hit: Hit
    fields: dict[str, _Field]
    name_key: str


def _candidates(types: list[dict]) -> list[_Candidate]:
    out = []
    for t in types:
        owner = f"{t['path']}:{t['line']}:{t['name']}"
        type_words = _Field(set(words(t["name"])))
        out.append(_Candidate(
            Hit(0.0, t["kind"], t.get("signature") or t["name"], t["path"], t["line"], t.get("summary"), owner),
            {"name": type_words, "summary": _Field(set(words(t.get("summary") or ""))),
             "context": _Field(set(words(t["module"])))},
            t["name"].lower(),
        ))
        for m in t.get("members", []):
            out.append(_Candidate(
                Hit(0.0, "member", f"{t['name']}.{m['signature']}", t["path"], m["line"], m.get("summary"), owner),
                {"name": _Field(set(words(m["name"]))), "summary": _Field(set(words(m.get("summary") or ""))),
                 "context": type_words},
                m["name"].lower(),
            ))
    return out


def search(types: list[dict], terms: list[str], limit: int = 10) -> list[Hit]:
    """Rank ``types`` (codemap.json's list) against ``terms``; best first, at most ``limit``."""
    query = query_words(terms)
    if not query:
        return []
    stems = [stem(q) for q in query]
    whole = "".join(query)
    candidates = _candidates(types)

    # One pass for raw per-word match strength; document frequency falls out of it.
    matched: list[tuple[_Candidate, list[float]]] = []
    df = [0] * len(query)
    for c in candidates:
        per_word = [
            max(FIELD_WEIGHTS[f] * _quality(q, qs, field) for f, field in c.fields.items())
            for q, qs in zip(query, stems)
        ]
        if any(per_word):
            matched.append((c, per_word))
            for i, s in enumerate(per_word):
                df[i] += s > 0
    idf = [math.log(1 + len(candidates) / n) if n else 0.0 for n in df]

    hits = []
    for c, per_word in matched:
        found = sum(1 for s in per_word if s > 0)
        score = sum(s * w for s, w in zip(per_word, idf)) * (found / len(query)) ** 2
        if c.name_key == whole:
            score *= WHOLE_NAME_BONUS
        if c.hit.kind == "member":
            score *= MEMBER_FACTOR
        c.hit.score = score
        hits.append(c.hit)

    hits.sort(key=lambda h: (-h.score, h.path, h.line))
    shown: list[Hit] = []
    per_type: dict[str, int] = {}
    for h in hits:
        if h.kind == "member":
            if per_type.get(h.owner, 0) >= MAX_PER_TYPE:
                continue
            per_type[h.owner] = per_type.get(h.owner, 0) + 1
        shown.append(h)
        if len(shown) == limit:
            break
    return shown


def format_hits(hits: list[Hit]) -> str:
    """Two lines per hit: what and where, then the summary. Compact enough for a model to read."""
    lines = []
    for h in hits:
        label = "" if h.kind in ("class", "member") else f" ({h.kind})"
        lines.append(f"{h.title}{label} — {h.path}:{h.line}")
        lines.append(f"    {h.summary or NO_SUMMARY}")
    return "\n".join(lines)
