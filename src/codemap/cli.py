"""Command-line entry point: codemap build | search | stats."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__
from .build import build
from .config import CONFIG_NAME, ConfigError, find_root, load
from .render import coverage
from .search import load_symbols, search
from .stats import report


def _config(args):
    root = Path(args.root).resolve() if args.root else find_root(Path.cwd())
    if root is None:
        raise ConfigError(f"no {CONFIG_NAME} found here or in any parent directory")
    return load(root)


def cmd_build(args) -> int:
    cfg = _config(args)
    if args.full:
        cache_file = cfg.output_path / "cache" / "files.json"
        cache_file.unlink(missing_ok=True)
    res = build(cfg, timestamp=os.environ.get("CODEMAP_TIMESTAMP"))
    for w in res.warnings:
        print(f"codemap: warning: {w}", file=sys.stderr)
    if not args.quiet:
        members = sum(len(s.members) for s in res.symbols)
        index = (cfg.output_path / "INDEX.md").relative_to(cfg.root)
        print(
            f"codemap: {len(res.symbols)} symbols, {members} members from {res.files} files "
            f"({res.parsed} parsed) in {res.seconds:.2f}s; {coverage(res.symbols):.0%} summarized. "
            f"Map: {index}"
        )
    return 0


def _symbols_or_build(cfg):
    if not (cfg.output_path / "codemap.json").is_file():
        build(cfg)
    return load_symbols(cfg.output_path)


def cmd_search(args) -> int:
    cfg = _config(args)
    hits = search(_symbols_or_build(cfg), " ".join(args.terms), limit=args.limit)
    if args.json:
        print(json.dumps(
            [{"score": h.score, "title": h.title, "location": h.location, "summary": h.summary} for h in hits],
            indent=1,
        ))
        return 0
    if not hits:
        print("No matches.")
        return 1
    for h in hits:
        print(f"{h.title}  ({h.location})")
        print(f"    {h.summary or '(no summary)'}")
    return 0


def cmd_stats(args) -> int:
    cfg = _config(args)
    print(report(_symbols_or_build(cfg)))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="codemap", description="A reuse map for AI-assisted codebases.")
    parser.add_argument("--version", action="version", version=f"codemap {__version__}")
    parser.add_argument("--root", help=f"project root (default: nearest directory with {CONFIG_NAME})")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("build", help="generate or refresh the map")
    p.add_argument("--quiet", action="store_true", help="print nothing unless something is wrong")
    p.add_argument("--full", action="store_true", help="ignore the cache and re-parse everything")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("search", help="find existing code by name and summary")
    p.add_argument("terms", nargs="+")
    p.add_argument("-n", "--limit", type=int, default=10)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("stats", help="counts, coverage, and the least-summarized modules")
    p.set_defaults(func=cmd_stats)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ConfigError as e:
        print(f"codemap: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
