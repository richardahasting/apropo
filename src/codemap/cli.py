"""Command-line entry point: ``codemap <command>``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from codemap import __version__
from codemap.config import ConfigError, find_config, load_config

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="codemap", description=__doc__)
    parser.add_argument("--version", action="version", version=f"codemap {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    build = sub.add_parser("build", help="generate or refresh .codemap/ (incremental)")
    build.add_argument("--quiet", action="store_true", help="print one summary line only")

    search = sub.add_parser("search", help="find types and methods by name and summary")
    search.add_argument("terms", nargs="+")

    check = sub.add_parser("check", help="exit nonzero if coverage is below threshold")
    check.add_argument("--base", help="git ref: also fail on new public types without summaries")

    sub.add_parser("stats", help="counts, coverage, and modules missing summaries")
    sub.add_parser("setup", help="prefetch the tree-sitter grammars the config needs")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    config_path = find_config(Path.cwd())
    if config_path is None:
        # No config means codemap is off for this repo. The SessionStart hook
        # relies on this being silent and successful under --quiet.
        if getattr(args, "quiet", False):
            return EXIT_OK
        print("codemap: no .codemap.toml found here or in any parent directory", file=sys.stderr)
        return EXIT_USAGE

    try:
        config = load_config(config_path)
    except ConfigError as e:
        print(f"codemap: {e}", file=sys.stderr)
        return EXIT_USAGE

    print(f"codemap: '{args.command}' is not implemented yet ({config.project_name})", file=sys.stderr)
    return EXIT_FAILED
