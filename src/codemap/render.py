"""Write the catalog: ``INDEX.md``, one ``<module>.md`` per module, and ``codemap.json``.

Every file is written atomically (temp file + rename), so a reader such as a
session-start hook never sees a half-written map. Module files left over from a
previous build are removed, but only files this module wrote before, as
recorded in ``codemap.json``; nothing else in the directory is touched.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from codemap.config import Config, ConfigError
from codemap.model import NO_SUMMARY

INDEX_NAME = "INDEX.md"
JSON_NAME = "codemap.json"
JSON_FORMAT = 1


def ensure_real_dir(root: Path, directory: Path) -> None:
    """Create ``directory`` under ``root``, refusing if any part of the way is a symlink.

    A repo can commit a symlink at ``.codemap`` or ``.codemap/cache``; following
    it would let a cloned repo make codemap write or delete files anywhere.
    """
    rel = directory.relative_to(root)  # ValueError if outside: a bug, not user input
    current = root
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            raise ConfigError(f"refusing to write through symlink {current}")
        if current.exists() and not current.is_dir():
            raise ConfigError(f"{current} exists and is not a directory")
        current.mkdir(exist_ok=True)


def write_atomic(path: Path, text: str) -> None:
    """Write via a fresh temp file in the same directory, then rename over ``path``.

    mkstemp creates a new file with O_EXCL, so a planted file or symlink can't
    redirect the write; the rename replaces a symlink at ``path`` itself rather
    than following it. Callers must have checked the directory with ensure_real_dir.
    """
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def outputs_exist(out: Path) -> bool:
    return (out / INDEX_NAME).is_file() and (out / JSON_NAME).is_file()


# Path segments too generic to name a module file after.
_GENERIC_SEGMENTS = frozenset({"src", "lib", "main", "java", "app", "source", "sources", "js", "ts"})


def module_filenames(modules: list[str]) -> dict[str, str]:
    """Short, unique file names: drop the prefix shared within each group of modules.

    Modules are grouped by their first segment, so Java packages and web
    directories in one repo are shortened separately. ``com.toodoo.board`` and
    ``com.toodoo.util.dates`` become ``board.md`` and ``util-dates.md``;
    ``toodoo-web/src/api`` becomes ``api.md``. A module equal to its group's
    shared prefix is named after its last non-generic segment
    (``toodoo-web/src`` -> ``toodoo-web.md``).
    """
    segments = {m: [s for s in re.split(r"[./]", m) if s] for m in modules}
    groups: dict[str, list[list[str]]] = defaultdict(list)
    for parts in segments.values():
        groups[parts[0] if parts else ""].append(parts)
    common = {key: os.path.commonprefix(members) for key, members in groups.items()}
    names: dict[str, str] = {}
    used: set[str] = set()
    for module in sorted(modules):
        parts = segments[module]
        rest = parts[len(common[parts[0] if parts else ""]):]
        if not rest:
            specific = [p for p in parts if p.lower() not in _GENERIC_SEGMENTS]
            rest = specific[-1:] or parts[-1:] or ["module"]
        stem = re.sub(r"[^a-z0-9_-]+", "-", "-".join(rest).lower()).strip("-") or "module"
        name, n = f"{stem}.md", 2
        while name in used or name == INDEX_NAME.lower():
            name, n = f"{stem}-{n}.md", n + 1
        used.add(name)
        names[module] = name
    return names


def _count(n: int) -> str:
    return f"{n} type" if n == 1 else f"{n} types"


def _pct(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 100


# Headings show at most this many record components; codemap.json keeps them all.
MAX_HEADING_PARAMS = 4


def split_top_level(params: str) -> list[str]:
    """Split on commas that are not inside <...>, (...) or [...]: "Map<K, V> m, int n" -> 2 parts."""
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(params):
        if ch in "<([":
            depth += 1
        elif ch in ">)]":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(params[start:i].strip())
            start = i + 1
    tail = params[start:].strip()
    return parts + [tail] if tail else parts


def shorten_signature(signature: str) -> str:
    """Abbreviate a long component list: "P(a, b, c, d, e, f)" -> "P(a, b, c, d, … 2 more)"."""
    head, paren, rest = signature.partition("(")
    if not paren or not rest.endswith(")"):
        return signature
    params = split_top_level(rest[:-1])
    if len(params) <= MAX_HEADING_PARAMS:
        return signature
    shown = ", ".join(params[:MAX_HEADING_PARAMS])
    return f"{head}({shown}, … {len(params) - MAX_HEADING_PARAMS} more)"


def _heading(t: dict) -> str:
    name = t["name"]
    if t.get("signature"):
        outer, _, _ = name.rpartition(".")
        signature = shorten_signature(t["signature"])
        name = f"{outer}.{signature}" if outer else signature
    kind = "" if t["kind"] == "class" else f" ({t['kind']})"
    return f"### {name}{kind} — {t['path']}:{t['line']}"


def render_module(module: str, types: list[dict]) -> str:
    lines = [f"# {module} ({_count(len(types))})", ""]
    for t in types:
        lines.append(_heading(t))
        lines.append(t["summary"] or NO_SUMMARY)
        for m in t["members"]:
            lines.append(f"- {m['signature']} — {m['summary']}" if m["summary"] else f"- {m['signature']}")
        lines.append("")
    return "\n".join(lines)


def render_index(config: Config, by_module: dict[str, list[dict]], files: dict[str, str], generated: str) -> str:
    total = sum(len(v) for v in by_module.values())
    summarized = sum(t["summary"] is not None for v in by_module.values() for t in v)
    header = [
        f"# {config.project_name} code map (generated {generated}, {_count(total)}, "
        f"{_pct(summarized, total)}% summarized)",
        "Before creating a class, interface, or public method, look here for one that already does the job. "
        "Open a module file for its types and methods, or run `codemap search <terms>`.",
        "",
    ]
    entries = []
    for module in sorted(by_module):
        types = by_module[module]
        covered = sum(t["summary"] is not None for t in types)
        entries.append(f"- {module} ({_count(len(types))}, {_pct(covered, len(types))}%) → {files[module]}")
    room = config.max_index_lines - len(header)
    if len(entries) > room:
        hidden = len(entries) - (room - 1)
        entries = entries[: room - 1] + [f"- … {hidden} more modules: see {JSON_NAME} or `codemap search`"]
    return "\n".join(header + entries) + "\n"


def write_outputs(config: Config, types: list[dict]) -> None:
    out = config.output_path
    ensure_real_dir(config.root, out)
    gitignore = out / ".gitignore"
    if not gitignore.exists():
        # The map is generated and machine-local: keep it out of git without
        # touching the repo's own .gitignore.
        write_atomic(gitignore, "*\n")

    by_module: dict[str, list[dict]] = defaultdict(list)
    for t in sorted(types, key=lambda t: (t["module"], t["path"], t["line"])):
        by_module[t["module"]].append(t)
    files = module_filenames(list(by_module))
    generated = datetime.now().strftime("%Y-%m-%d %H:%M")

    previous = _previous_module_files(out / JSON_NAME)
    for module, module_types in by_module.items():
        write_atomic(out / files[module], render_module(module, module_types))
    for stale in previous - set(files.values()):
        (out / stale).unlink(missing_ok=True)

    write_atomic(out / INDEX_NAME, render_index(config, by_module, files, generated))
    write_atomic(
        out / JSON_NAME,
        json.dumps(
            {
                "format": JSON_FORMAT,
                "project": config.project_name,
                "generated": generated,
                "module_files": files,
                "types": [t for module in sorted(by_module) for t in by_module[module]],
            },
            indent=1,
            ensure_ascii=False,
        ),
    )


def load_catalog(out: Path) -> dict | None:
    """Read ``codemap.json``, or None if it is missing, unreadable, or another format."""
    try:
        catalog = json.loads((out / JSON_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(catalog, dict) or catalog.get("format") != JSON_FORMAT:
        return None
    return catalog if isinstance(catalog.get("types"), list) else None


def _previous_module_files(json_path: Path) -> set[str]:
    try:
        names = json.loads(json_path.read_text(encoding="utf-8"))["module_files"].values()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()
    # Only plain names this module could have written; never follow a path elsewhere.
    return {n for n in names if isinstance(n, str) and re.fullmatch(r"[a-z0-9_-]+\.md", n)}
