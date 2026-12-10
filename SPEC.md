# codemap: a reuse map for AI-assisted codebases

*Working name. Spec v0.1, December 10, 2026.*

## Problem

AI coding sessions start without memory of the code they wrote earlier. Asked to build a feature, the model builds what the feature needs, whether or not something close already exists. Over time the codebase picks up duplicates: classes and methods that do nearly the same job in different places.

Example: a sweep of toodoo (about 246,000 lines, written by Claude over a year) found 69 duplication issues in under an hour. Fixing them removed a net 1,236 lines of production code. That's ordinary drift, not a disaster, but it was avoidable.

The cure is cheap once you have it: before writing something new, look for something that already does the job. The model skips that step because searching a large codebase is slow and costs context. codemap makes the search cheap.

## Goals

1. Generate a compact, always-current catalog of a codebase's public building blocks: types and their public methods, each with a one-line summary taken from the code's own doc comments.
2. Make that catalog cheap for a model to search: a small index and per-module files, plus a search command.
3. Work across projects and languages from day one. It is not a toodoo feature.
4. Plug into Claude Code at the user level, so every project with a config file gets it with no per-project setup beyond the config.
5. Keep generated output out of git, so stacked branches never conflict over it.

## Non-goals

- Not a documentation website. Javadoc and TypeDoc already do that.
- Not a duplicate *detector*. Clone detectors (PMD CPD, jscpd) and the periodic sweep cover that. codemap is for *prevention*.
- No automatic refactoring.

## Prior art to review first

- **Aider "repo map":** tree-sitter-based map of symbols, ranked for relevance and sent to the model. Closest existing idea. Read its approach before building.
- **universal-ctags:** fast, many languages, but no doc summaries.
- **Javadoc / TypeDoc (+ typedoc-plugin-markdown):** right source data, output far too large.

Decision point after review: build, fork, or wrap.

**Decided 2026-12-10: build.** Aider's repo map was reviewed; see [docs/prior-art/aider-repomap.md](docs/prior-art/aider-repomap.md). It discards doc comments, ignores visibility, and produces a chat-relative excerpt rather than a complete catalog. We borrow its identifier weighting for `search` ranking, and its lesson that a cache must be disposable.

## Architecture

### Implementation

- **Language:** Python 3.11+, distributed as a CLI installable with `pipx` or `uv tool install`. Chosen over Rust and Go on 2026-12-10: parsing runs in tree-sitter's C code whatever language calls it, so speed wasn't a deciding factor (see the measured baseline under Performance targets). Rust is the port target if a single self-contained binary is wanted when the project goes public.
- **Parallelism:** a process pool, not threads. py-tree-sitter holds the GIL while parsing, so threads measured *slower* than serial. Each worker parses one file and returns plain, picklable entries (no tree objects cross processes); this is the same unit the per-file cache stores. Small incremental builds stay serial, because starting the pool costs more than it saves.
- **Parsing:** tree-sitter via `tree-sitter-language-pack` (prebuilt grammars). Use only its `get_language()` with `tree_sitter.Parser`; its built-in `process()` extractor misses Javadoc and exported TS doc comments. Pin the version: 2.x broke the 1.x API.
- **Grammars download at first use** (into `~/.cache/tree-sitter-language-pack/<version>/`). `codemap setup` prefetches the grammars a config names, and every other command fails quietly with a one-line hint if one is missing.
- **Doc comments** come from the comment node immediately preceding each declaration, found by a small per-language walker:
  - Java: only a `/**` block comment counts; `//` and `/* */` do not. Annotations sit inside `modifiers`, so they don't separate the Javadoc from its declaration.
  - TypeScript: when the declaration's parent is an `export_statement`, the doc comment precedes the parent, not the declaration. Decorators sit on the `export_statement` too, so they don't break this.
- **TypeScript / JavaScript public API** (one extractor for both, `extract/ecmascript.py`; decided 2026-12-10):
  - Public means exported: inline (`export class X`) or by an export clause (`export { x }`, `export default x`). Re-exports from other files are skipped; they are cataloged where they are defined. `.d.ts` files are skipped.
  - Exported functions, including `const` arrow functions and calls wrapping one (`React.memo(...)`, `forwardRef(...)`), are entries of their own (kind `function`), since components and hooks are the main reusable units.
  - An exported `const` object literal with function members is an entry of kind `object` (API clients such as `cardApi = { get: ... }`), without getter/setter trimming. Data-only constants are not cataloged.
  - Class members follow the Java rules (public and protected; undocumented constructors and accessors trimmed), minus `private`, `#private`, and `_underscored` names. A JSDoc `@private` or `@internal` tag hides any item. Overloads collapse into one entry.
- **Why not JavaParser:** Java-only. tree-sitter gives one code path for every language.

### Languages, in priority order

| Phase | Language | Doc comment source |
|---|---|---|
| 1 | Java | Javadoc |
| 1 | TypeScript / TSX | TSDoc / JSDoc |
| 2 | Python | docstrings |
| 1 | JavaScript / JSX (ES modules; done 2026-12-10. CommonJS out of scope: Richard's JS is all under 3 years old and uses ES modules) | JSDoc |
| 3 | Go, shell | as available |

### Summary extraction rules

- The summary is the doc comment's first sentence: text up to the first period followed by whitespace, or up to the first block tag (`@param`, `@return`, etc.).
- HTML tags and `{@link X}` / `{@code X}` are stripped to plain text.
- If there is no doc comment, the summary is `(no summary)` and the item is counted toward coverage.
- Default scope is public and protected types and members (decided 2026-12-10). Protected counts because base-class helpers are exactly what a subclass should reuse. Private and package-private items are excluded, configurable.
- Undocumented boilerplate is trimmed (decided 2026-12-10): constructors, no-argument getters (`getX()`, `isX()`) and one-argument setters (`setX(v)`) are listed only when they have a doc comment. On toodoo this cut members from 4,910 to 2,019 and raised member coverage from 38% to 84%.
- A type's line carries its shape when there is one: record components (`Point(double x, double y)`) and type parameters (`Cache<K, V>`). Record components are not repeated as accessor members.

### Configuration: `.codemap.toml` at the repo root

```toml
[project]
name = "toodoo"

[[source]]
path = "backend/src/main/java"
language = "java"

[[source]]
path = "web/src"
language = "typescript"
exclude = ["**/*.test.ts", "**/__generated__/**"]

[output]
dir = ".codemap"          # gitignored
max_index_lines = 300

[check]
min_type_coverage = 0.90  # share of public types with a summary
```

The presence of this file is what turns codemap on for a project.

### Output, written to `.codemap/` (gitignored)

**`INDEX.md`** is one line per module or package: name, one-line description (from `package-info.java`, a module README, or blank), type count, coverage. It must stay under `max_index_lines`.

```
# toodoo code map (generated 2026-12-10 07:52, 612 types, 94% summarized)
- com.toodoo.board — Board and column domain model (38 types) → board.md
- com.toodoo.util.dates — Date parsing and formatting helpers (6 types) → util-dates.md
```

**`<module>.md`** is one entry per public type, with its public methods indented below:

```
### DateRangeFormatter — util/dates/DateRangeFormatter.java:14
Formats a start/end pair as a human-readable range.
- format(LocalDate start, LocalDate end): String — Formats both dates, collapsing shared month/year.
- formatRelative(LocalDate d, Clock c): String — "today", "yesterday", or a short date.
```

**`codemap.json`** holds the same data, machine-readable, for tools and the search command.

**`cache/`** holds per-file content hashes, so rebuilds only re-parse changed files.

### CLI

| Command | Purpose |
|---|---|
| `codemap build [--quiet]` | Generate or refresh `.codemap/`. Incremental by default. |
| `codemap search <terms...> [-n N]` | Rank types and methods by name and summary match. Prints top N (default 10) with path and summary. Refreshes the map first, so it sees code written earlier in the session. |
| `codemap check` | Exit nonzero if coverage is below threshold, or if public types added since `--base <ref>` lack summaries. For CI. |
| `codemap stats` | Counts, coverage (by language and kind), and the modules with the most types missing summaries. Refreshes the map first. |
| `codemap setup` | Prefetch the tree-sitter grammars the config needs. Run once after install; the plugin runs it too. |

### Search ranking

Keyword ranking, implemented 2026-12-10 (`search.py`; the weights are constants at the top):

- Every type and every member is a candidate. Identifiers are split into words (`parseISODate` → parse, iso, date), so plain-word queries find camelCase and snake_case names. Stopwords are dropped from the query.
- A query word matches a candidate word exactly (1.0), by a shared stem (0.8: check/checking, format/formatter), or as a prefix of 4+ letters (0.35: config/configuration). Stems, not bare prefixes, carry the middle tier, so "check" does not pull in "checklist".
- Fields are weighted: name 3, summary 1, context 0.5 (the owning type for a member, the module for a type).
- Each word's score is multiplied by its IDF, so a rare word counts more than a common one. This is the general form of Aider's "defined in many files ×0.1".
- Partial matches are damped by (words matched / query words)²; a name equal to the whole query run together scores ×2; members score ×0.85 against types; at most 3 members of any one type are listed.
- Measured on toodoo (1,342 types, 2,367 members): 0.07 s to rank, 0.11 to 0.14 s for the whole command including the refresh.

### Performance targets

- Cold build of toodoo (about 98,000 production lines, Java + TypeScript): under 15 seconds.
- Warm incremental build with no changes: under 1 second. This matters because it runs at every session start.
- **Measured baseline** (spike, 2026-12-10, linuxserver, 20 cores): toodoo has 1,286 Java/TS files (9.2 MB, 2.18 M syntax nodes). Parsing all of it and walking every node took 0.96 s serially, 1.2 to 1.4 s with threads, and **0.20 s with 8 processes**. Parsing (C) was about 60% of serial time.

## Claude Code integration: a plugin, installed once at user level

1. **SessionStart hook.** If `.codemap.toml` exists, run `codemap build --quiet` and print one line: `codemap: 612 types indexed (94% summarized). Check .codemap/INDEX.md before creating new classes or methods.` If there's no config, it does nothing. It never fails the session: if grammars are missing or the build errors, it prints a one-line hint instead.
2. **Reuse rule.** This snippet goes in the user-level CLAUDE.md:
   > Before creating a new class, interface, module, or public method, search the code map (`codemap search` or `.codemap/`) for existing code that does the same or nearly the same job. If something fits most of the need, extend or reuse it. If you create something new anyway, state in the plan which candidates you considered and why they didn't fit. Things that only look alike can stay separate; don't force a shared abstraction.
3. **`reuse-scout` subagent** (`model: haiku`; tools: Read, Grep, Glob, and Bash limited to `codemap search`). Input: a description of what's about to be built. Output: up to five candidates, each with path, summary, and one line on fit. The main model makes the final call.
4. **`/codemap-backfill` skill.** Writes missing class-level doc comments, in batches by module, for human review. This is the one-time catch-up for existing codebases.
5. **Phase 3, optional: PreToolUse hook on Write** for new source files. It runs `codemap search` on the new file's type name and feeds the candidates back before the write proceeds. It will be noisy until tuned.

## Milestones

**M1: Generator (Java + TypeScript)**
- tree-sitter extraction, summary rules, config, `build`, `search`, `stats`
- Incremental cache
- Tests: fixture repos per language; golden-file output tests
- Run against toodoo. Acceptance: meets performance targets; INDEX.md under 300 lines; spot-check of 20 random entries shows correct summaries.

**M2: Claude Code plugin**
- SessionStart hook, CLAUDE.md snippet, `reuse-scout` agent
- Acceptance: in a fresh toodoo session, asking for a feature that overlaps existing code produces a plan naming the existing code.

**M3: Coverage and CI**
- `codemap check` with `--base`
- `/codemap-backfill` skill; run on toodoo until coverage is 90% or higher
- Example CI step for GitHub Actions

**M4: Breadth**
- Python support; PreToolUse hook; README and install docs good enough for someone else to use

## Risks

- **Stale or wrong summaries.** The map is only as honest as the doc comments. Mitigated by `check` in CI and a review of backfill output.
- **Wrong abstractions.** An aggressive reuse rule pushes the model to merge things that should stay apart. The rule text explicitly allows "different on purpose."
- **Noise.** A big index costs context. That's why the index is capped and detail lives in per-module files the model opens on demand.
- **Haiku misses.** The scout will miss subtle semantic matches. The periodic sweep, run on a stronger model, is the backstop.

## Open questions

1. Final name (check `codemap` against PyPI and npm).
2. ~~Public or private repo, and license.~~ Decided: GPL-3.0. Private for now; will go public later.
3. Should `search` use embeddings later, or is keyword ranking enough? Start with keywords and measure.
   **Measured 2026-12-10:** 24 queries phrased as an assistant describes code it is about to write (e.g. "hide a card from the board without deleting it" → `archiveCard`), each with known right answers in toodoo. Embeddings: `jina-embeddings-v2-base-en` on the macmini's Ollama (the model OpenBrain uses), one vector per entry from its name split into words plus its summary.

   | | right answer in top 5 | MRR |
   |---|---|---|
   | keyword (current) | 18/24 | 0.46 |
   | vectors | 23/24 | 0.80 |
   | hybrid, reciprocal rank fusion | 20/24 | 0.72 |

   With outsider wording ("task" for card, "iteration" for sprint), all three drop: 16, 21 and 18 of 24. Vectors win on paraphrase, which is exactly the duplication case: the would-be duplicate is described in different words from the existing code. Plain RRF *loses* to vectors alone, because on paraphrased queries keyword search's top 5 is mostly noise and RRF gives it an equal vote. Costs: 37 s to embed all 3,709 entries cold over the LAN (incremental after that, cached per entry by text hash), 62 ms to embed a query. Not yet decided: whether to adopt, where the embedder runs (Ollama URL vs. in-process model), and how to keep the SessionStart hook fast when a cold embed takes 37 s.
