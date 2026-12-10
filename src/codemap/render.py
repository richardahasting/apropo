"""Write INDEX.md, one markdown file per module, and codemap.json."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from . import __version__

if TYPE_CHECKING:
    from .build import BuildResult
    from .config import Config
    from .model import Symbol

NO_SUMMARY = "(no summary)"


MODULE_DIR = "modules"


def module_filenames(modules) -> dict[str, str]:
    """Map each module to a unique, filesystem-safe file path under modules/.

    Lowercased so the names are stable on case-insensitive filesystems.
    """
    names: dict[str, str] = {}
    used: set[str] = set()
    for module in sorted(modules):
        slug = re.sub(r"[^A-Za-z0-9_]+", "-", module).strip("-").lower() or "root"
        candidate, n = slug, 2
        while candidate in used:
            candidate, n = f"{slug}-{n}", n + 1
        used.add(candidate)
        names[module] = f"{MODULE_DIR}/{candidate}.md"
    return names


def coverage(symbols: list["Symbol"]) -> float:
    if not symbols:
        return 1.0
    return sum(1 for s in symbols if s.summary) / len(symbols)


def _n(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


def _pct(x: float) -> str:
    return f"{round(x * 100)}%"


def group_by_module(symbols: list["Symbol"]) -> dict[str, list["Symbol"]]:
    groups: dict[str, list[Symbol]] = defaultdict(list)
    for s in symbols:
        groups[s.module].append(s)
    for syms in groups.values():
        syms.sort(key=lambda s: (s.name.lower(), s.path, s.line))
    return dict(sorted(groups.items()))


def render_module(module: str, syms: list["Symbol"], description: str | None) -> str:
    lines = [f"# {module}", ""]
    if description:
        lines += [description, ""]
    lines += [f"{_n(len(syms), 'symbol')}, {_pct(coverage(syms))} summarized.", ""]
    for s in syms:
        lines.append(f"### {s.kind} {s.name} — {s.path}:{s.line}")
        if s.signature:
            lines.append(f"`{s.signature}`")
        lines.append(s.summary or NO_SUMMARY)
        for m in s.members:
            lines.append(f"- `{m.signature}` — {m.summary or NO_SUMMARY}")
        lines.append("")
    return "\n".join(lines)


def render_index(cfg: "Config", groups, descriptions, files, stamp: str) -> str:
    all_syms = [s for syms in groups.values() for s in syms]
    header = [
        f"# {cfg.name} code map",
        "",
        f"Generated {stamp} by codemap {__version__}. "
        f"{_n(len(all_syms), 'symbol')} in {_n(len(groups), 'module')}, {_pct(coverage(all_syms))} summarized.",
        "Open a module file for details, or run `codemap search <terms>`.",
        "",
    ]
    entries = []
    for module, syms in groups.items():
        desc = descriptions.get(module)
        desc_txt = f" — {desc}" if desc else ""
        entries.append(
            f"- {module}{desc_txt} ({_n(len(syms), 'symbol')}, {_pct(coverage(syms))} summarized) "
            f"→ {files[module]}"
        )
    budget = max(cfg.max_index_lines - len(header) - 1, 1)
    if len(entries) > budget:
        dropped = len(entries) - budget + 1
        entries = entries[: budget - 1] + [
            f"- … {dropped} more modules not listed (index capped at {cfg.max_index_lines} lines). "
            "See codemap.json or use `codemap search`."
        ]
    return "\n".join(header + entries) + "\n"


def write_outputs(cfg: "Config", result: "BuildResult", timestamp: str | None = None) -> None:
    out: Path = cfg.output_path
    out.mkdir(parents=True, exist_ok=True)
    stamp = timestamp or datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    groups = group_by_module(result.symbols)

    files = module_filenames(groups)
    mod_dir = out / MODULE_DIR
    mod_dir.mkdir(exist_ok=True)
    # Clear module files from earlier builds; the output directory belongs to codemap.
    for old in mod_dir.glob("*.md"):
        old.unlink()

    for module, syms in groups.items():
        (out / files[module]).write_text(
            render_module(module, syms, result.module_descriptions.get(module)), encoding="utf-8"
        )
    (out / "INDEX.md").write_text(render_index(cfg, groups, result.module_descriptions, files, stamp), encoding="utf-8")

    doc = {
        "codemap_version": __version__,
        "generated": stamp,
        "project": cfg.name,
        "modules": {
            module: {
                "description": result.module_descriptions.get(module),
                "file": files[module],
                "symbols": [s.to_dict() for s in syms],
            }
            for module, syms in groups.items()
        },
    }
    tmp = out / "codemap.json.tmp"
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    tmp.replace(out / "codemap.json")
    (out / ".gitignore").write_text("*\n", encoding="utf-8")
