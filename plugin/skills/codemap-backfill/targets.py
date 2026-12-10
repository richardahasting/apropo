#!/usr/bin/env python3
"""List the code-map entries that have no summary, for /codemap-backfill.

Reads .codemap/codemap.json (run `codemap build` first) and prints one line per type or member
whose summary is null, grouped by module, as `path:line  kind  name`. A type marked
`(no summary)` is a target itself; a type without the mark already has a summary and is printed
only as the parent of its unsummarized members, which are indented below it as
`path:line  signature`. Lines point at the declaration's name, not where its comment goes.

--counts prints, per module, how many types and members are summarized out of how many: use it
for the before and after figures (`codemap stats` drops a module once its types are all done, and
counts members only project-wide). When nothing matches, it says so instead of printing nothing.

    targets.py [--root DIR] [--module PREFIX] [--path PREFIX] [--types-only] [--counts]

--root is the directory holding .codemap/ (default: the nearest parent with a .codemap.toml).
--module keeps modules whose name starts with PREFIX (e.g. toodoo-web/src/api or com.toodoo.timer);
--path keeps files whose path starts with PREFIX (e.g. toodoo-web/src/api/client.ts).
"""
import argparse
import collections
import json
import sys
import tomllib
from pathlib import Path


def find_root(start: Path) -> Path:
    """The nearest directory at or above START that holds a .codemap.toml."""
    for directory in (start, *start.parents):
        if (directory / ".codemap.toml").is_file():
            return directory
    sys.exit("targets.py: no .codemap.toml here or above; pass --root")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path)
    parser.add_argument("--module", default="")
    parser.add_argument("--path", default="")
    parser.add_argument("--types-only", action="store_true")
    parser.add_argument("--counts", action="store_true", help="only per-module counts")
    args = parser.parse_args()

    root = args.root or find_root(Path.cwd())
    try:
        out_dir = tomllib.loads((root / ".codemap.toml").read_text()).get("output", {}).get("dir", ".codemap")
    except (OSError, tomllib.TOMLDecodeError):
        out_dir = ".codemap"
    data_file = root / out_dir / "codemap.json"
    if not data_file.is_file():
        sys.exit(f"targets.py: {data_file} is missing; run `codemap build` in {root}")
    types = [t for t in json.loads(data_file.read_text())["types"]
             if t["module"].startswith(args.module) and t["path"].startswith(args.path)]

    by_module = collections.defaultdict(list)
    for entry in types:
        members = [] if args.types_only else [m for m in entry.get("members", []) if not m.get("summary")]
        if not entry.get("summary") or members:
            by_module[entry["module"]].append((entry, members))

    if args.counts:
        totals = collections.defaultdict(lambda: [0, 0, 0, 0])
        for entry in types:
            row = totals[entry["module"]]
            row[0] += 1 if entry.get("summary") else 0
            row[1] += 1
            members = entry.get("members", [])
            row[2] += sum(1 for m in members if m.get("summary"))
            row[3] += len(members)
        for module, (ts, tt, ms, mt) in sorted(totals.items(), key=lambda kv: kv[1][0] - kv[1][1]):
            print(f"{module}: types {ts}/{tt} ({100 * ts // max(tt, 1)}%), "
                  f"members {ms}/{mt} ({100 * ms // max(mt, 1)}%) summarized")
        if not totals:
            print("no types match the filter")
        return

    if not by_module:
        print("0 targets remaining" if types else "no types match the filter")
        return

    for module in sorted(by_module, key=lambda m: -len(by_module[m])):
        rows = by_module[module]
        missing_types = sum(1 for entry, _ in rows if not entry.get("summary"))
        missing_members = sum(len(members) for _, members in rows)
        print(f"## {module}: {missing_types} types, {missing_members} members without a summary")
        for entry, members in sorted(rows, key=lambda row: (row[0]["path"], row[0]["line"])):
            mark = "" if entry.get("summary") else "  (no summary)"
            print(f"{entry['path']}:{entry['line']}  {entry['kind']}  {entry['name']}{mark}")
            for member in members:
                print(f"    {entry['path']}:{member['line']}  {member['signature'] or member['name']}")


if __name__ == "__main__":
    main()
