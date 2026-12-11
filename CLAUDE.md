# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Status

M1–M3 done; M4 in progress. Done: Java, TypeScript/JavaScript and Python extractors, `apropo build` (cache, process pool, outputs), `search` (vectors via Ollama or a local model, keyword fallback), `embed`, `stats`, `setup`. Plugin: SessionStart hook (map + reuse rule), `reuse-scout` agent, `apropo mcp` search tool, `/apropo-backfill` skill. `check` (coverage gate plus `--base` new-code rule; design in SPEC.md, "The check"), running in toodoo's CI. Write-time check (optional PreToolUse hook; SPEC.md, "The write-time check"), on trial in toodoo until its log is reviewed. Not yet: module descriptions in INDEX.md. CommonJS (`module.exports`) is out of scope: the JS codebases are all ES modules. `SPEC.md` is the authoritative design and holds the milestones, risks, and open questions. Read it before starting any work.

Decided: **build** our own (see `docs/prior-art/aider-repomap.md`), in **Python**, with a **process pool** for parallelism. Read SPEC.md's doc-comment adjacency rules and parallelism note before writing extraction code; both came from measured spikes and are easy to get wrong.

Summary sentences skip the abbreviations in `summary.ABBREVIATIONS` (e.g., i.e., etc., vs.). The list is meant to grow: when a real summary gets cut short by an abbreviation, add it there and add a test case.

## Commands

```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # one-time dev setup
.venv/bin/python -m pytest -q                                # all tests  (CI: .github/workflows/tests.yml, 3.11–3.13 + macOS)
.venv/bin/python -m pytest tests/test_summary.py -k strip    # one file / by name
.venv/bin/apropo --help                                     # CLI (also: python -m apropo)
APROPO_UPDATE_GOLDEN=1 .venv/bin/python -m pytest -q        # regenerate golden files; review the diff
.venv/bin/pip install -e '.[dev,local]'                      # add the local embedder (fastembed)
```

Tests never use the developer's embedder settings: `tests/conftest.py` gives each test empty user settings and `APROPO_EMBEDDER=none`. Tests that need vectors patch `cli.make_embedder` with a fake.

To try `build` on a real repo without leaving files in it, use a scratch dir with a symlink to its source tree and a `.apropo.toml` there.

The CLI looks for `.apropo.toml` in the current directory and its parents. With no config, `build --quiet` exits 0 silently (the SessionStart hook depends on this); every other command exits 2. `build --quiet` never exits nonzero: it is hook mode and prints a one-line hint instead.

Code layout: `extract/` turns one file into `TypeEntry` records (the unit workers run and the cache stores); `build.py` finds files, consults the cache, and runs extraction; `render.py` writes `.apropo/`; `search.py`, `stats.py` and `check.py` read `apropo.json` (each runs an incremental build first, so they never see a stale map). Vector search: `settings.py` (user-level embedder choice, never the repo's), `embed.py` (Ollama / fastembed), `vectors.py` (the per-embedder index, keyed by embedding-text hash, so it needs no fingerprint). Changing `search.embedding_text` or `_type_text` re-embeds everything; measure first with `bench/search_eval.py` (see SPEC.md, Vector search). The cache is keyed by a fingerprint of the extraction code (`model.py`, `summary.py`, `extract/*.py`): changing any of them re-parses everything. A separate fingerprint of `render.py` rewrites the outputs without re-parsing. A new module that affects either output must be added to the matching fingerprint in `build.py`.

## What apropo is

A CLI that writes a compact, searchable catalog of a codebase's public types and methods, each with a one-line summary taken from its own doc comment. An AI assistant searches the catalog before creating new code, so it reuses what already exists instead of duplicating it. apropo *prevents* duplication. It is not a clone detector, a docs site, or a refactoring tool.

## Architecture (from SPEC.md)

- **Stack:** Python 3.11+, distributed as a CLI installed with `pipx` / `uv tool install`. Parsing goes through tree-sitter via `tree-sitter-language-pack`. Every language shares one code path, which is why JavaParser and other single-language parsers were rejected.
- **Doc comments:** taken from the comment node immediately before each declaration. The summary is the first sentence (up to the first period followed by whitespace, or the first block tag such as `@param`), with HTML and `{@link}`/`{@code}` stripped. Items with no doc comment get `(no summary)` and still count toward coverage. The default scope is public types and public methods only.
- **Language phases:** 1 = Java and TypeScript/TSX, 2 = Python, 3 = JavaScript, Go, and shell. Done: Java, TS/TSX, JS, Python. Go and shell evaluated and deferred (SPEC.md, below the language table).
- **Activation:** apropo runs only in repos that have a `.apropo.toml` at the root. With no config file, every command and hook does nothing.
- **Output** (`.apropo/`, gitignored so stacked branches never conflict over it):
  - `INDEX.md`: one line per module, hard-capped at `max_index_lines` (default 300) to save context.
  - `<module>.md`: per-type entries with their methods. The model opens these only when it needs the detail.
  - `apropo.json`: the same data in machine-readable form, used by `search`.
  - `cache/`: per-file content hashes, so incremental builds only re-parse changed files.
- **CLI:** `build [--quiet]` (incremental), `search <terms>` (keyword ranking for now; embeddings are an open question), `check [--base <ref>]` (CI coverage gate), `stats`.
- **Performance targets** (these are hard requirements, because `build` runs at every session start): a cold build of toodoo in under 15 s, and a warm no-change build in under 1 s.
- **Claude Code plugin** (`plugin/`; marketplace at `.claude-plugin/marketplace.json`; validate with `claude plugin validate .`; test with `claude --plugin-dir ./plugin`): a SessionStart hook that runs `apropo build --quiet` and adds the reuse rule to the session, a `reuse-scout` Haiku subagent whose only search is the `apropo mcp` tool (plugin agents cannot narrow Bash), a `/apropo-backfill` skill, and an optional PreToolUse hook on Write (the write check).

## Testing approach (planned)

- One fixture repo per language, with golden-file tests of the generated output.
- The real-world acceptance target is toodoo, checked out at `/home/richard/projects/toodoo`. Each milestone in SPEC.md has acceptance criteria measured against it.

## Workflow

Richard and Claude are the only developers, and work is linear. Commit and push straight to `main`: no feature branches, PRs, or per-change GitHub issues. This overrides the global "never push to the default branch" and "issue before code" defaults for this repo only. Reconfirmed on 2026-12-10, after the prototype worked and the repo went public ("for now, push to main"). The other git safety rails still apply: never `git add .`, `--amend`, or `--no-verify`.

## Project facts

- License: GPL-3.0 (`LICENSE`). Public on GitHub since 2026-12-10.
- Name: `apropo` (renamed from the working name `codemap` on 2026-12-10, which was taken on PyPI and npm). Command, package, config file `.apropo.toml`, output `.apropo/`, env vars `APROPO_*`.
