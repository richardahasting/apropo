"""``codemap stats``: counts, coverage, and where the missing summaries are."""

from __future__ import annotations

import os
from collections import Counter, defaultdict

from codemap.extract import GRAMMARS

_LANGUAGE_BY_SUFFIX = {suffix: lang for lang, suffixes in GRAMMARS.items() for suffix in suffixes}
WORST_MODULES = 10


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole) if whole else 100}%"


def language_of(path: str) -> str:
    return _LANGUAGE_BY_SUFFIX.get(os.path.splitext(path)[1], "other")


def format_stats(catalog: dict, min_type_coverage: float) -> str:
    types: list[dict] = catalog["types"]
    files: dict[str, str] = catalog.get("module_files", {})
    members = [m for t in types for m in t.get("members", [])]
    typed = sum(1 for t in types if t.get("summary"))
    membered = sum(1 for m in members if m.get("summary"))
    target = round(100 * min_type_coverage)
    status = "meets" if not types or typed / len(types) >= min_type_coverage else "below"

    lines = [
        f"codemap: {catalog.get('project', '?')} (generated {catalog.get('generated', '?')})",
        f"  types:   {len(types):>6}  {_pct(typed, len(types)):>4} summarized ({status} the {target}% target)",
        f"  members: {len(members):>6}  {_pct(membered, len(members)):>4} summarized",
    ]

    by_language: dict[str, list[dict]] = defaultdict(list)
    for t in types:
        by_language[language_of(t["path"])].append(t)
    if len(by_language) > 1:
        lines.append("")
        lines.append("By language:")
        for lang, ts in sorted(by_language.items(), key=lambda kv: -len(kv[1])):
            done = sum(1 for t in ts if t.get("summary"))
            noun = "type " if len(ts) == 1 else "types"
            lines.append(f"  {lang:<12} {len(ts):>6} {noun}  {_pct(done, len(ts)):>4}")

    kinds = Counter(t["kind"] for t in types)
    lines.append("")
    lines.append("By kind: " + ", ".join(f"{k} {n}" for k, n in kinds.most_common()))

    missing: dict[str, list[int]] = defaultdict(lambda: [0, 0])  # module -> [missing, total]
    for t in types:
        missing[t["module"]][1] += 1
        if not t.get("summary"):
            missing[t["module"]][0] += 1
    worst = sorted(((m, c) for m, c in missing.items() if c[0]), key=lambda mc: (-mc[1][0], mc[0]))
    if worst:
        lines.append("")
        lines.append("Types without a summary, most first:")
        width = max(len(m) for m, _ in worst[:WORST_MODULES])
        for module, (gap, total) in worst[:WORST_MODULES]:
            lines.append(f"  {module:<{width}}  {gap:>4} of {total:<4} ({_pct(total - gap, total)} done)"
                         f"  {files.get(module, '')}")
        if len(worst) > WORST_MODULES:
            rest = sum(c[0] for _, c in worst[WORST_MODULES:])
            lines.append(f"  ... {rest} more types in {len(worst) - WORST_MODULES} other modules")
    return "\n".join(lines)
