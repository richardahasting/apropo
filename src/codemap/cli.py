"""Command-line entry point: ``codemap <command>``."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from codemap import __version__
from codemap.build import build
from codemap.config import Config, ConfigError, find_config, load_config
from codemap.extract import GrammarUnavailable, load_grammars

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="codemap", description=__doc__)
    parser.add_argument("--version", action="version", version=f"codemap {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    build_cmd = sub.add_parser("build", help="generate or refresh .codemap/ (incremental)")
    build_cmd.add_argument("--quiet", action="store_true",
                       help="hook mode: print one summary line, always exit 0")
    build_cmd.add_argument("--force", action="store_true", help="ignore the cache and rebuild everything")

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

    quiet = getattr(args, "quiet", False)
    try:
        config = load_config(config_path)
        if args.command == "build":
            return _build(config, quiet=quiet, force=args.force)
        if args.command == "setup":
            return _setup(config)
    except (ConfigError, GrammarUnavailable) as e:
        hint = " (run `codemap setup` while online)" if isinstance(e, GrammarUnavailable) else ""
        if quiet:
            # Hook mode: one line on stdout, and never fail the session.
            print(f"codemap: map not updated: {e}{hint}")
            return EXIT_OK
        print(f"codemap: {e}{hint}", file=sys.stderr)
        return EXIT_USAGE if isinstance(e, ConfigError) else EXIT_FAILED

    print(f"codemap: '{args.command}' is not implemented yet ({config.project_name})", file=sys.stderr)
    return EXIT_FAILED


def _build(config: Config, *, quiet: bool, force: bool) -> int:
    result = build(config, force=force)
    index = os.path.relpath(config.output_path / "INDEX.md")
    coverage = round(100 * result.coverage)
    if quiet:
        line = (f"codemap: {result.types} types indexed ({coverage}% summarized). "
                f"Check {index} before creating new classes or methods.")
        if result.errors:
            line += f" ({len(result.errors)} files failed; run `codemap build` for details.)"
        print(line)
        return EXIT_OK
    print(f"codemap: {result.files} files ({result.parsed} parsed, {result.reused} cached) "
          f"in {result.seconds:.2f}s: {result.types} types, {coverage}% summarized"
          f"{'' if result.wrote else ', unchanged'} -> {index}")
    for path, message in result.errors[:10]:
        print(f"  failed: {path}: {message}", file=sys.stderr)
    if len(result.errors) > 10:
        print(f"  ... and {len(result.errors) - 10} more", file=sys.stderr)
    return EXIT_FAILED if result.errors else EXIT_OK


def _setup(config: Config) -> int:
    grammars = load_grammars(config.languages)
    print(f"codemap: grammars ready: {', '.join(grammars)}")
    return EXIT_OK
