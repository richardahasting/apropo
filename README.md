# apropo

[![tests](https://github.com/richardahasting/apropo/actions/workflows/tests.yml/badge.svg)](https://github.com/richardahasting/apropo/actions/workflows/tests.yml)
[![license: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)

**`apropos` for your codebase.** apropo builds a small, searchable map of a codebase's classes and methods, each with a one-line summary taken from its own doc comment. AI coding assistants search the map before writing new code, so they reuse what already exists instead of quietly writing a second copy.

Java · TypeScript/TSX · JavaScript · Python. Built on tree-sitter. Includes a Claude Code plugin; the map and CLI work with any assistant.

- [Why](#why) · [Quick start](#quick-start) · [What you get](#what-you-get) · [Using it with Claude Code](#using-it-with-claude-code) · [Install](#install) · [Configuration](#configuration) · [Vector search](#vector-search) · [Commands](#commands) · [CI](#ci) · [Troubleshooting](#troubleshooting) · [FAQ](#faq)

## Why

An assistant working in a large codebase can't see most of it. Asked to "let users hide a card and bring it back later", it can easily write a `CardVisibilityService`, even though `archiveCard` and `unarchiveCard` already exist and are wired through the service, the REST API, the web client and the MCP tools. (The examples here are from toodoo, a Java and TypeScript task board.) Nothing fails; the codebase just grows a second way to do the same thing. The bigger the codebase and the less obvious its names, the more often this happens.

apropo gives the assistant the question it's missing: *does something like this already exist?* As with Unix `apropos`, you search by what the code does, not by a name you'd have to know in advance:

```
$ apropo search hide a card from the board and restore it later
cardApi.archive(id: number) — toodoo-web/src/api/client.ts:328
    Archives a card, hiding it from the board until it is unarchived.
CardController.archiveCard(Long cardId): ResponseEntity<ApiResponse<CardSummary>> — toodoo-core/src/main/java/com/toodoo/controller/CardController.java:658
    PUT /cards/{cardId}/archive Archive a card, hiding it from the active board view.
CardService.unarchiveCard(Long cardId): Card — toodoo-core/src/main/java/com/toodoo/service/CardService.java:1323
    Restore an archived card.
```

The summaries are the code's own doc comments, so the map costs nothing to generate, is rebuilt in a fraction of a second whenever it's used, and gets better as the documentation does.

## Quick start

```bash
pipx install 'apropo[local] @ git+https://github.com/richardahasting/apropo'   # Python 3.11+
cd your-repo
cat > .apropo.toml <<'TOML'
[project]
name = "myapp"

[[source]]
path = "src"
language = "python"        # java, typescript, javascript or python
TOML
apropo setup                       # one-time: downloads grammars and the search model
apropo build                       # writes .apropo/ (gitignored automatically)
apropo search parse a date string  # find existing code by what it does
apropo stats                       # how much of the code has a summary
```

Then add the Claude Code plugin, so every session in a repo with `.apropo.toml` starts with the map:

```bash
claude plugin install apropo --marketplace richardahasting/apropo
```

In repos without `.apropo.toml`, apropo and the plugin do nothing.

## What you get

`apropo build` writes `.apropo/`. `INDEX.md` is one line per module, small enough to load at every session start:

```markdown
# apropo code map (generated 2026-12-10 16:18, 86 types, 64% summarized)
Before creating a class, interface, or public method, look here for one that already does the job. Open a module file for its types and methods, or run `apropo search <terms>`.

- src/apropo (77 types, 61%) → apropo.md
- src/apropo/extract (9 types, 89%) → extract.md
```

Each module file lists its public types and functions, with their methods, `path:line`, and the first sentence of their doc comment:

```markdown
### GrammarUnavailable(Exception) — src/apropo/extract/__init__.py:56
A tree-sitter grammar could not be loaded (usually: not downloaded, and offline).

### extract_file(language: str, path: Path, rel_path: str) -> list[TypeEntry] (function) — src/apropo/extract/__init__.py:90
Read, parse, and extract one file.
```

`apropo search` ranks the same entries by what they do:

```
$ apropo search write a file without leaving it half written
write_atomic(path: Path, text: str) -> None (function) — src/apropo/render.py:44
    Write via a fresh temp file in the same directory, then rename over `path`.
```

Undocumented items show as `(no summary)`. They still count toward coverage, which is the point: `apropo stats` shows the gaps module by module, the `/apropo-backfill` skill drafts the missing doc comments for review, and `apropo check` keeps new code from adding more.

## Using it with Claude Code

The plugin wires the map into every session in a repo that has `.apropo.toml`:

- **At session start** it refreshes the map and tells the model, in one line, how many types are indexed and to run `apropo search` before creating a class or method. This alone does most of the work: asked to build something that exists, the model searches first, finds it, and reuses it.
- **`search` MCP tool**, so the model and its subagents can search without shell access.
- **`reuse-scout` agent** (runs on Haiku, about half a cent a call): give it a description of what's about to be built and it returns up to five existing candidates, each with a verdict such as "reuse as is" or "related, but different because…".
- **`/apropo-backfill` skill**: drafts the missing doc comments one module at a time, for you to review, so the map's coverage goes up.
- **Write check** (experimental, off unless `[write_check] enabled = true`): if the model is about to create a new file whose classes look like existing code, the write is stopped once, with the candidates:

  ```
  apropo: before creating toodoo-core/src/main/java/com/toodoo/service/CardVisibilityService.java, check whether existing code already does this job:
  - new CardVisibilityService (Hides a card from the board without deleting it, and restores it later.) resembles:
      CardService.snoozeCard(Long cardId, LocalDateTime snoozedUntil): Card — toodoo-core/src/main/java/com/toodoo/service/CardService.java:1111  Snooze a card until a future point in time, hiding it from default views.
      cardApi.archive(id: number) — toodoo-web/src/api/client.ts:328  Archives a card, hiding it from the board until it is unarchived.
      CardController.archiveCard(Long cardId): ResponseEntity<ApiResponse<CardSummary>> — toodoo-core/src/main/java/com/toodoo/controller/CardController.java:658  PUT /cards/{cardId}/archive Archive a card, hiding it from the active board view.
  If one of these fits, reuse or extend it instead. If not, write the file again and it will go through; this check runs once per file.
  ```

  In that session the model read the archive endpoint, concluded it already did the job, and didn't write the file. The check only speaks up when several existing entries agree closely, never auto-approves anything, and needs vector search. Its thresholds are being tuned in a trial ([#4](https://github.com/richardahasting/apropo/issues/4)).

## Install

**Requirements:** Python 3.11 or newer, and git for `apropo check`. Tested on Linux and macOS. apropo isn't on PyPI yet; install from GitHub.

1. **The CLI:** `pipx install 'apropo[local] @ git+https://github.com/richardahasting/apropo'` (or `pip install -e '.[local]'` in a clone).
   - `[local]` adds an embedded model for search by meaning: about 140 MB installed, plus a 125 MB model that `apropo setup` downloads once. Leave it off for a small install that searches by keyword, or by meaning through Ollama (see "Vector search").
2. **The Claude Code plugin:** `claude plugin install apropo --marketplace richardahasting/apropo`, or `/plugin install apropo --marketplace richardahasting/apropo` inside a session. On Claude Code before 2.1.275, run `/plugin marketplace add richardahasting/apropo` first, then `/plugin install apropo@apropo`.
3. **Per repo:** add `.apropo.toml` at the root (see "Configuration"), then `apropo setup` and `apropo build`.

To turn apropo off for a repo, delete `.apropo.toml` (and `.apropo/`). To remove it, `pipx uninstall apropo` and `claude plugin uninstall apropo`.

## Configuration

`.apropo.toml`, at the repo root. Paths are relative to it and must stay inside the repo.

```toml
[project]
name = "myapp"                     # required

[[source]]                         # one or more
path = "src/main/java"
language = "java"

[[source]]
path = "web/src"
language = "typescript"            # covers .ts, .tsx, .mts, .cts (not .d.ts)
exclude = ["**/*.test.ts", "**/__generated__/**"]

[output]
dir = ".apropo"                    # default
max_index_lines = 300              # default; INDEX.md never grows past this

[check]
min_type_coverage = 0.90           # default; used by `apropo check`

[write_check]
enabled = false                    # default; see below
```

| Key | Meaning |
|---|---|
| `[[source]] path` | A directory to catalog. Use one `[[source]]` per language. |
| `[[source]] language` | `java` (`.java`), `typescript` (`.ts`, `.tsx`, `.mts`, `.cts`), `javascript` (`.js`, `.jsx`, `.mjs`, `.cjs`) or `python` (`.py`; `.pyi` stubs are skipped). |
| `[[source]] exclude` | Globs relative to the source path: `**/` is any number of directories, `*` stays within one, `?` is one character. Hidden directories, `node_modules`, `site-packages` and `__pycache__` are always skipped. |
| `[output] dir` | Where the map goes. It writes its own `.gitignore`, so it is never committed. |
| `[check] min_type_coverage` | The share of types that must have a summary for `apropo check` to pass. |
| `[write_check] enabled` | Experimental (see "Using it with Claude Code"). With the plugin, when Claude is about to create a new source file, search the map for each public type in it and, if existing code looks like it does the same job, stop the write once and show the candidates. Writing the file again goes through. Needs a vector index; without one it stays quiet. |

What counts as public, per language: Java, public and protected; TypeScript and JavaScript, exported; Python, no leading underscore, or exactly `__all__` when a module defines it. Undocumented boilerplate (constructors, getters, setters, overrides, properties) is left out. SPEC.md has the full rules.

The embedder is chosen per user, never per repo: see "Vector search".

## Vector search

`apropo search` ranks by meaning when an embedder is configured. You choose it in `~/.config/apropo/config.toml` (never in the repo):

```toml
[embedder]
kind = "local"      # "local" (embedded model), "ollama", "none", or "auto" (local if installed)

[embedder.local]
model = "jinaai/jina-embeddings-v2-small-en"

[embedder.ollama]
url = "http://localhost:11434"
model = "jina/jina-embeddings-v2-base-en"
```

Without an embedder, search uses keyword ranking. See SPEC.md, "Vector search", for the measurements behind the defaults.

## Commands

| Command | What it does |
|---|---|
| `apropo build [--quiet]` | Refresh `.apropo/` (incremental). `--quiet` is the hook mode. |
| `apropo search <words> [-n N] [--keyword]` | Find existing types and methods by what they do. |
| `apropo check [--base REF]` | CI gate: fail if type coverage is below `[check] min_type_coverage`, or if public types or methods added since the merge base with REF have no summary. |
| `apropo stats` | Coverage by language, kind and module; vector index status. |
| `apropo embed` | Bring the vector index up to date (the hook does this in the background). |
| `apropo setup` | Download grammars and check the embedder. |
| `apropo mcp` | The plugin's MCP server (stdio). |

## CI

```yaml
# .github/workflows/apropo.yml
name: apropo
on: pull_request
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0            # check --base needs the history back to the merge base
      - uses: actions/setup-python@v7
        with:
          python-version: "3.12"
      - run: pip install 'apropo @ git+https://github.com/richardahasting/apropo'
      - run: apropo setup && apropo check --base origin/${{ github.base_ref }}
```

Findings show as annotations on the pull request's diff. For an existing codebase, start `[check] min_type_coverage` at today's level (`apropo stats` shows it) and raise it as coverage grows.

### Catching missing doc comments earlier

`apropo check` runs in CI. To see a missing summary while writing the code instead, add the matching linter rule. It's the same rule apropo enforces: public types and methods need a doc comment.

- **Java, Checkstyle:** inside `TreeWalker`, add
  ```xml
  <module name="MissingJavadocType"><property name="scope" value="public"/></module>
  <module name="MissingJavadocMethod">
    <property name="scope" value="public"/>
    <property name="allowMissingPropertyJavadoc" value="true"/>
  </module>
  ```
  Checkstyle also flags getters, setters and overrides, which apropo leaves out of the map. If that's too noisy, keep only `MissingJavadocType`.
- **TypeScript and JavaScript, ESLint:** `eslint-plugin-jsdoc` with `"jsdoc/require-jsdoc": ["warn", { "publicOnly": true, "require": { "ClassDeclaration": true, "FunctionDeclaration": true, "MethodDefinition": true, "ArrowFunctionExpression": true } }]`.

Both lint every public item, not just new ones. In a codebase that isn't documented yet, start them as warnings, or rely on `apropo check --base`, which flags only what a change adds.

## Troubleshooting

- **`grammar '…' is not available`:** grammars download on first use. Run `apropo setup` once while online.
- **Search says it's "using keyword ranking for now":** the vector index is still being built in the background, which takes about a minute on a 4,000-entry codebase over Ollama. `apropo stats` shows progress; `apropo embed` builds it in the foreground.
- **"(no close matches; the nearest entries are below, probably unrelated)":** nothing scored clearly above an off-topic query. Rephrase in terms of what the code does, or try `--keyword` for names.
- **Lots of `(no summary)`:** the map is only as good as the doc comments. `apropo stats` lists the modules with the most gaps; `/apropo-backfill` drafts them.
- **The plugin seems inactive:** it only acts in repos with `.apropo.toml`, and it needs the `apropo` CLI on the `PATH` of the shell Claude Code runs in.
- **The write check never fires:** Claude Code loads hooks when a session starts, so a session that was already running when you installed or updated the plugin doesn't have it; start a new one. It also stays quiet until the repo has a vector index (a new worktree copies one from the repo's other checkouts), and it only looks at files that don't exist yet, inside a configured `[[source]]`.

## FAQ

**Why not just use ctags?** ctags finds a symbol when you already know its name. An assistant about to write `formatDuration` doesn't know that `humanizeElapsed` exists. apropo pairs every public name with what it does, in the code's own words, and searches by meaning. It also leaves out private code and boilerplate, so the whole map fits in a session's context.

**Why not commit the map?** It's derived from the code, so a committed copy would go stale or conflict on every branch. Rebuilding is cheap: on a 3,900-entry codebase a cold build takes 0.2 s and a no-change build 0.07 s, and the plugin runs it at every session start.

**Why doc comments, not AI-written summaries?** Doc comments are reviewed with the code, versioned with it, and read by humans too. A summary generated at map time would cost tokens on every build and could drift from what the code says. When doc comments are missing, `/apropo-backfill` drafts them into the source, where they get reviewed like any other change.

**Does my code leave my machine?** Only if you configure an embedder that runs elsewhere, such as Ollama on another host. A repo's `.apropo.toml` can't choose the embedder. Keyword search and the `local` embedder never send anything anywhere.

**What about other assistants?** The map is plain Markdown and JSON, and `apropo search` is a CLI, so any assistant that can read files or run commands can use them. The plugin is Claude Code's integration.

## Project

apropo is young but in daily use on a 3,900-entry Java and TypeScript codebase. [SPEC.md](SPEC.md) holds the design, the decisions with the measurements behind them, and the milestones. Licensed under the [GPL-3.0](LICENSE).

## Contributing

Bug reports about the map are the most useful contribution: code it should have surfaced, or a summary that came out wrong. See [CONTRIBUTING.md](CONTRIBUTING.md); security issues go through [SECURITY.md](SECURITY.md).
