"""Counts and coverage for a built map."""

from __future__ import annotations

from collections import Counter

from .model import Symbol
from .render import coverage, group_by_module


def report(symbols: list[Symbol], worst: int = 10) -> str:
    groups = group_by_module(symbols)
    members = [m for s in symbols for m in s.members]
    member_cov = (sum(1 for m in members if m.summary) / len(members)) if members else 1.0
    kinds = Counter(s.kind for s in symbols)
    by_lang: dict[str, list[Symbol]] = {}
    for s in symbols:
        by_lang.setdefault(s.language, []).append(s)

    lines = [
        f"Symbols: {len(symbols)} in {len(groups)} modules "
        f"({', '.join(f'{n} {k}' for k, n in kinds.most_common())})",
        f"Members: {len(members)}",
        f"Summarized: {coverage(symbols):.0%} of symbols, {member_cov:.0%} of members",
    ]
    for lang, syms in sorted(by_lang.items()):
        lines.append(f"  {lang}: {len(syms)} symbols, {coverage(syms):.0%} summarized")
    ranked = sorted(
        ((coverage(syms), -len(syms), mod, syms) for mod, syms in groups.items() if len(syms) >= 3),
    )
    ranked = [r for r in ranked if r[0] < 1.0][:worst]
    if ranked:
        lines.append("Least summarized modules (3+ symbols):")
        for cov, _, mod, syms in ranked:
            missing = sum(1 for s in syms if not s.summary)
            lines.append(f"  {cov:4.0%}  {mod}  ({missing} of {len(syms)} missing)")
    return "\n".join(lines)
