"""Command-line entry point: ``apropo <command>``."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from apropo import __version__
from apropo.build import build
from apropo.config import Config, ConfigError, config_for_file, find_config, load_config
from apropo.extract import GrammarUnavailable, load_grammars
from apropo.render import ensure_real_dir, load_catalog
from apropo.search import candidates, entry_texts, format_hits, looks_like_identifier, search, vector_search
from apropo.settings import load_embedder_settings, settings_path
from apropo.stats import format_stats

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
# A search embeds up to this many new entries itself (a few seconds at most);
# more than that goes to a background job, and this search uses keywords.
INLINE_EMBED_MAX = 256
# The write check embeds fewer: about 1.5 s. Typically the entries merged since
# the checkout a new worktree borrowed its vectors from (30 on toodoo).
HOOK_EMBED_MAX = 64


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="apropo", description=__doc__)
    parser.add_argument("--version", action="version", version=f"apropo {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    build_cmd = sub.add_parser("build", help="generate or refresh .apropo/ (incremental)")
    build_cmd.add_argument("--quiet", action="store_true",
                       help="hook mode: print one summary line, always exit 0")
    build_cmd.add_argument("--force", action="store_true", help="ignore the cache and rebuild everything")

    search = sub.add_parser("search", help="find types and methods by name and summary")
    search.add_argument("terms", nargs="+")
    search.add_argument("-n", "--limit", type=int, default=10, help="most results to show (default 10)")
    search.add_argument("--keyword", action="store_true", help="keyword ranking only, even if vectors are on")

    embed = sub.add_parser("embed", help="bring the vector index up to date (the hook runs this in the background)")
    embed.add_argument("--quiet", action="store_true", help="print nothing unless it fails")

    check = sub.add_parser("check", help="CI gate: fail if coverage is below the minimum, or new code lacks summaries")
    check.add_argument("--base", metavar="REF",
                       help="also fail on public types and methods added since the merge base with REF "
                            "(e.g. origin/main) that have no summary")

    sub.add_parser("stats", help="counts, coverage, and modules missing summaries")
    sub.add_parser("setup", help="prefetch the tree-sitter grammars the config needs")
    sub.add_parser("mcp", help="serve `search` as an MCP tool on stdio (the Claude Code plugin starts this)")
    hook = sub.add_parser("hook", help="the plugin's tool hooks (payload on stdin)")
    hook.add_argument("event", choices=["pre-write"])
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "mcp":
        # Runs in every session the plugin is enabled in, apropo repo or not:
        # it finds the config per call, not at startup.
        from apropo.mcp import serve
        return serve()
    if args.command == "hook":
        return _pre_write_hook(sys.stdin.read())

    config_path = find_config(Path.cwd())
    if config_path is None:
        # No config means apropo is off for this repo. The SessionStart hook
        # relies on this being silent and successful under --quiet.
        if getattr(args, "quiet", False):
            return EXIT_OK
        print("apropo: no .apropo.toml found here or in any parent directory", file=sys.stderr)
        return EXIT_USAGE

    quiet = getattr(args, "quiet", False)
    try:
        config = load_config(config_path)
        if args.command == "build":
            return _build(config, quiet=quiet, force=args.force)
        if args.command == "setup":
            return _setup(config)
        if args.command == "search":
            return _search(config, args.terms, args.limit, keyword_only=args.keyword)
        if args.command == "embed":
            return _embed(config, quiet=quiet)
        if args.command == "stats":
            return _stats(config)
        if args.command == "check":
            return _check(config, args.base)
    except (ConfigError, GrammarUnavailable) as e:
        hint = " (run `apropo setup` while online)" if isinstance(e, GrammarUnavailable) else ""
        if quiet:
            # Hook mode: one line on stdout, and never fail the session.
            print(f"apropo: map not updated: {e}{hint}")
            return EXIT_OK
        print(f"apropo: {e}{hint}", file=sys.stderr)
        return EXIT_USAGE if isinstance(e, ConfigError) else EXIT_FAILED

    print(f"apropo: '{args.command}' is not implemented yet ({config.project_name})", file=sys.stderr)
    return EXIT_FAILED


def _build(config: Config, *, quiet: bool, force: bool) -> int:
    result = build(config, force=force)
    index = os.path.relpath(config.output_path / "INDEX.md")
    coverage = round(100 * result.coverage)
    background = _start_embed_if_needed(config)
    if quiet:
        # Lead with search: reading module files by hand is keyword matching,
        # and misses code described in other words (acceptance runs, 2026-12-10).
        line = (f"apropo: {result.types} types indexed ({coverage}% summarized). "
                f"Before creating a new class or method, run `apropo search <what it does>`; "
                f"overview in {index}.")
        if result.errors:
            line += f" ({len(result.errors)} files failed; run `apropo build` for details.)"
        print(line)
        return EXIT_OK
    print(f"apropo: {result.files} files ({result.parsed} parsed, {result.reused} cached) "
          f"in {result.seconds:.2f}s: {result.types} types, {coverage}% summarized"
          f"{'' if result.wrote else ', unchanged'} -> {index}")
    if background:
        print(f"apropo: embedding {background} entries in the background (or run `apropo embed`)")
    for path, message in result.errors[:10]:
        print(f"  failed: {path}: {message}", file=sys.stderr)
    if len(result.errors) > 10:
        print(f"  ... and {len(result.errors) - 10} more", file=sys.stderr)
    return EXIT_FAILED if result.errors else EXIT_OK


def _setup(config: Config) -> int:
    grammars = load_grammars(config.languages)
    print(f"apropo: grammars ready: {', '.join(grammars)}")
    settings = load_embedder_settings()
    embedder = make_embedder(settings)
    if embedder is None:
        print("apropo: embedder off: search uses keyword ranking. For vector search, set\n"
              f"  [embedder] kind = \"ollama\" (with url) or \"local\" in {settings_path()},\n"
              "  and for local: pip install 'apropo[local]'")
        return EXIT_OK
    try:
        print(f"apropo: embedder ready: {embedder.check()} (from {settings.source})")
    except _unavailable() as e:
        print(f"apropo: embedder not usable: {e}", file=sys.stderr)
        return EXIT_FAILED
    return EXIT_OK


def _fresh_catalog(config: Config, notes: list[str] | None = None) -> dict | None:
    """Bring the map up to date, then read it.

    Refreshing first means a search mid-session sees classes written minutes
    ago; a warm build costs a few hundredths of a second. If the refresh fails
    (grammars missing offline, a file that won't parse), the last map is still
    worth searching, so warn and go on.
    """
    try:
        result = build(config)
        if result.errors:
            _note(f"{len(result.errors)} files failed to parse; run `apropo build` for details", notes)
    except GrammarUnavailable as e:
        _note(f"map not refreshed: {e}", notes)
    catalog = load_catalog(config.output_path)
    if catalog is None:
        _note("no usable map; run `apropo build`", notes)
    return catalog


def make_embedder(settings):
    """The configured embedder, or None. Imported late: it pulls in numpy (~0.1 s)."""
    if settings.kind == "none":
        return None
    from apropo.embed import make_embedder as make
    return make(settings)


def _vectors():
    from apropo import vectors
    return vectors


def _unavailable():
    from apropo.embed import EmbedderUnavailable
    return EmbedderUnavailable


def _note(message: str, notes: list[str] | None = None) -> None:
    """Tell the reader why something degraded: on stderr, or into ``notes`` for the MCP server."""
    if notes is None:
        print(f"apropo: {message}", file=sys.stderr)
    else:
        notes.append(message)


# Set by the MCP server, which lives for a whole session: keep each embedder
# (and the local model it loaded) instead of building one per search.
REUSE_EMBEDDERS = False
_embedders: dict = {}


def _embedder_for(settings):
    if not REUSE_EMBEDDERS:
        return make_embedder(settings)
    if settings not in _embedders:
        _embedders[settings] = make_embedder(settings)
    return _embedders[settings]


def _start_embed_if_needed(config: Config) -> int:
    """Start ``apropo embed`` in the background if the vector index is behind.

    Returns how many entries it will embed (0: nothing started). Runs inside
    the SessionStart hook, so it never raises and never waits.
    """
    try:
        embedder = make_embedder(load_embedder_settings())
        catalog = load_catalog(config.output_path) if embedder else None
        if catalog is None:
            return 0
        missing = _vectors().state(config, entry_texts(catalog["types"]), embedder.id).missing
        if missing:
            _spawn_embed(config)
        return missing
    except Exception:
        return 0


def _spawn_embed(config: Config) -> None:
    log_dir = config.output_path / "cache"
    ensure_real_dir(config.root, log_dir)
    log = os.open(log_dir / "embed.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        # -P: don't put the working directory (the repo, possibly hostile) on sys.path.
        subprocess.Popen(
            [sys.executable, "-P", "-m", "apropo", "embed", "--quiet"],
            cwd=config.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log,
            start_new_session=True,
        )
    finally:
        os.close(log)


def _ready_matrix(config: Config, texts: list[str], embedder, inline_max: int):
    """The index's matrix, after filling small gaps; ``matrix`` is None if the gaps were too big.

    First copies what the repo's other worktrees already have: a new worktree
    would otherwise search by keyword, and the write check stay silent, until a
    background embed finished (about a minute on toodoo). Then embeds what is
    still missing if that is at most ``inline_max`` entries.
    """
    vectors = _vectors()
    loaded = vectors.matrix(config, texts, embedder.id)
    if loaded.matrix is None:
        with vectors.exclusive(config) as mine:  # not mine: an embed is running; don't race it
            if mine:
                if vectors.borrow(config, texts, embedder.id):
                    loaded = vectors.matrix(config, texts, embedder.id)
                if loaded.matrix is None and loaded.missing <= inline_max:
                    vectors.update(config, texts, embedder, borrow_first=False)
                    loaded = vectors.matrix(config, texts, embedder.id)
    return loaded


def _vector_hits(config: Config, types: list[dict], terms: list[str], limit: int, notes=None):
    """Rank by vectors, or return None (after saying why) to fall back to keywords."""
    try:
        embedder = _embedder_for(load_embedder_settings())
    except ConfigError as e:
        _note(f"{e}; using keyword ranking", notes)
        return None
    if embedder is None:
        return None
    cands = candidates(types)
    try:
        loaded = _ready_matrix(config, [c.text for c in cands], embedder, INLINE_EMBED_MAX)
        if loaded.matrix is None:
            _spawn_embed(config)
            _note(f"the vector index is missing {loaded.missing} entries and is being built in the background; "
                  "using keyword ranking for now", notes)
            return None
        query = embedder.embed_query(" ".join(terms))
        return vector_search(cands, loaded.matrix, query, limit, floor=loaded.floor)
    except (_unavailable(), OSError, ConfigError) as e:
        _note(f"vector search unavailable ({e}); using keyword ranking", notes)
        return None


def run_search(config: Config, terms: list[str], limit: int = 10, *,
               keyword_only: bool = False, notes: list[str] | None = None) -> str | None:
    """The search results as text, or None if there is no usable map. Shared by the CLI and MCP."""
    catalog = _fresh_catalog(config, notes)
    if catalog is None:
        return None
    limit = max(1, limit)
    hits = None
    if not keyword_only and not looks_like_identifier(terms):
        hits = _vector_hits(config, catalog["types"], terms, limit, notes)
    if hits is None:
        hits = search(catalog["types"], terms, limit=limit)
    if not hits:
        return f"apropo: nothing matches {' '.join(terms)!r}"
    return format_hits(hits)


def _search(config: Config, terms: list[str], limit: int, *, keyword_only: bool = False) -> int:
    text = run_search(config, terms, limit, keyword_only=keyword_only)
    if text is None:
        return EXIT_FAILED
    print(text)
    return EXIT_OK


def _hook_vector_hits(config: Config, types: list[dict]):
    """``vector_hits`` for the write check: (hits, floor) from an up-to-date index, or None.

    Embeds at most a few dozen entries inline (a hook must be fast): an index
    further behind starts the background embed, and the check stays quiet this time.
    """
    try:
        embedder = _embedder_for(load_embedder_settings())
    except ConfigError:
        return lambda terms: None
    if embedder is None:
        return lambda terms: None
    cands = candidates(types)
    loaded = _ready_matrix(config, [c.text for c in cands], embedder, HOOK_EMBED_MAX)
    if loaded.matrix is None:
        _spawn_embed(config)
        return lambda terms: None

    def hits(terms: list[str]):
        query = embedder.embed_query(" ".join(terms))
        return vector_search(cands, loaded.matrix, query, 10, floor=loaded.floor), loaded.floor
    return hits


def _session_repo(session_dir: Path, root: Path) -> bool:
    """Whether the repo at ``root`` is the session's: it contains the session's
    directory, or is another git worktree of the session's repository."""
    from apropo.gitfiles import same_repository
    session = os.path.normpath(os.path.abspath(session_dir))
    return (Path(session).is_relative_to(os.path.normpath(os.path.abspath(root)))
            or same_repository(Path(session), root))


def _pre_write_hook(payload_text: str) -> int:
    """PreToolUse on Write: block a new file once if existing code looks like it does the same job.

    Always exits 0. Silence lets the write through the normal permission flow;
    the only decision it ever returns is "deny" (never "allow", which would skip
    the user's permission prompt). Any failure is silent: a broken check must
    never stop someone writing a file.
    """
    import json
    from apropo.hook import first_time, format_findings, log_check, new_file_findings, repo_relative

    try:
        payload = json.loads(payload_text)
        tool_input = payload.get("tool_input") or {}
        file_path, content = tool_input.get("file_path"), tool_input.get("content")
        if payload.get("tool_name") != "Write" or not isinstance(file_path, str) or not isinstance(content, str):
            return EXIT_OK
        session_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or ".")
        target = Path(file_path)
        if not target.is_absolute():
            target = Path(payload.get("cwd") or session_dir) / target
        # The repo the file is going into, which needn't be the checkout the
        # session started in: a session in the main checkout writes into its
        # worktrees. But only the session's own repo: a file dropped into some
        # other directory must not switch on that directory's config.
        config_path = config_for_file(target)
        if config_path is None or not _session_repo(session_dir, config_path.parent):
            return EXIT_OK
        config = load_config(config_path)
        if not config.write_check:
            return EXIT_OK
        catalog = _fresh_catalog(config, notes=[])
        if catalog is None:
            return EXIT_OK
        findings = new_file_findings(config, str(target), content, _hook_vector_hits(config, catalog["types"]))
        rel = repo_relative(config, target)
        if findings is None or rel is None:
            return EXIT_OK
        session = str(payload.get("session_id", ""))
        if not findings:
            log_check(config, session, rel, "quiet", [])
            return EXIT_OK
        if not first_time(config, session, rel):
            log_check(config, session, rel, "retried", findings)
            return EXIT_OK
        log_check(config, session, rel, "stopped", findings)
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": format_findings(rel, findings),
        }}))
    except Exception as e:  # noqa: BLE001 - see the docstring
        print(f"apropo: write check skipped: {e}", file=sys.stderr)
    return EXIT_OK


def _check(config: Config, base_ref: str | None) -> int:
    from apropo.check import GitError, format_result, run_check

    result = build(config)
    if result.errors:
        # A gate that silently skipped unparseable files would pass code it never read.
        print(f"apropo check: FAILED: {len(result.errors)} files could not be parsed", file=sys.stderr)
        for path, message in result.errors[:10]:
            print(f"  {path}: {message}", file=sys.stderr)
        return EXIT_FAILED
    catalog = load_catalog(config.output_path)
    if catalog is None:
        print("apropo check: FAILED: no usable map after building", file=sys.stderr)
        return EXIT_FAILED
    try:
        outcome = run_check(config, catalog, base_ref)
    except GitError as e:
        print(f"apropo check: {e}", file=sys.stderr)
        return EXIT_USAGE
    print(format_result(outcome, github=os.environ.get("GITHUB_ACTIONS") == "true"))
    return EXIT_OK if outcome.ok else EXIT_FAILED


def _stats(config: Config) -> int:
    catalog = _fresh_catalog(config)
    if catalog is None:
        return EXIT_FAILED
    print(format_stats(catalog, config.min_type_coverage))
    print(_vector_status(config, catalog))
    return EXIT_OK


def _vector_status(config: Config, catalog: dict) -> str:
    try:
        embedder = make_embedder(load_embedder_settings())
    except ConfigError as e:
        return f"\nVectors: settings error: {e}"
    if embedder is None:
        return "\nVectors: off (keyword search only; see `apropo setup`)"
    st = _vectors().state(config, entry_texts(catalog["types"]), embedder.id)
    return f"\nVectors: {embedder.id}, {st.total - st.missing} of {st.total} entries embedded"


def _embed(config: Config, *, quiet: bool) -> int:
    catalog = _fresh_catalog(config)
    if catalog is None:
        return EXIT_FAILED
    embedder = make_embedder(load_embedder_settings())
    if embedder is None:
        if not quiet:
            print("apropo: the embedder is off (keyword search only); see `apropo setup`")
        return EXIT_OK
    vectors = _vectors()
    with vectors.exclusive(config) as mine:
        if not mine:
            if not quiet:
                print("apropo: another `apropo embed` is already running here")
            return EXIT_OK
        try:
            result = vectors.update(config, entry_texts(catalog["types"]), embedder)
        except _unavailable() as e:
            _note(f"embedding failed: {e}")
            return EXIT_FAILED
    if not quiet:
        print(f"apropo: {result.embedded} of {result.total} entries embedded "
              f"in {result.seconds:.1f}s with {embedder.id}")
    return EXIT_OK
