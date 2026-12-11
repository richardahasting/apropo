# apropo: a reuse map for AI-assisted codebases

*Working name. Spec v0.1, December 10, 2026.*

## Problem

AI coding sessions start without memory of the code they wrote earlier. Asked to build a feature, the model builds what the feature needs, whether or not something close already exists. Over time the codebase picks up duplicates: classes and methods that do nearly the same job in different places.

Example: a sweep of toodoo (about 246,000 lines, written by Claude over a year) found 69 duplication issues in under an hour. Fixing them removed a net 1,236 lines of production code. That's ordinary drift, not a disaster, but it was avoidable.

The cure is cheap once you have it: before writing something new, look for something that already does the job. The model skips that step because searching a large codebase is slow and costs context. apropo makes the search cheap.

## Goals

1. Generate a compact, always-current catalog of a codebase's public building blocks: types and their public methods, each with a one-line summary taken from the code's own doc comments.
2. Make that catalog cheap for a model to search: a small index and per-module files, plus a search command.
3. Work across projects and languages from day one. It is not a toodoo feature.
4. Plug into Claude Code at the user level, so every project with a config file gets it with no per-project setup beyond the config.
5. Keep generated output out of git, so stacked branches never conflict over it.

## Non-goals

- Not a documentation website. Javadoc and TypeDoc already do that.
- Not a duplicate *detector*. Clone detectors (PMD CPD, jscpd) and the periodic sweep cover that. apropo is for *prevention*.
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
- **Grammars download at first use** (into `~/.cache/tree-sitter-language-pack/<version>/`). `apropo setup` prefetches the grammars a config names, and every other command fails quietly with a one-line hint if one is missing.
- **Doc comments** come from the comment node immediately preceding each declaration, found by a small per-language walker:
  - Java: only a `/**` block comment counts; `//` and `/* */` do not. Annotations sit inside `modifiers`, so they don't separate the Javadoc from its declaration.
  - TypeScript: when the declaration's parent is an `export_statement`, the doc comment precedes the parent, not the declaration. Decorators sit on the `export_statement` too, so they don't break this.
- **TypeScript / JavaScript public API** (one extractor for both, `extract/ecmascript.py`; decided 2026-12-10):
  - Public means exported: inline (`export class X`) or by an export clause (`export { x }`, `export default x`). Re-exports from other files are skipped; they are cataloged where they are defined. `.d.ts` files are skipped.
  - Exported functions, including `const` arrow functions and calls wrapping one (`React.memo(...)`, `forwardRef(...)`), are entries of their own (kind `function`), since components and hooks are the main reusable units.
  - An exported `const` object literal with function members is an entry of kind `object` (API clients such as `cardApi = { get: ... }`), without getter/setter trimming. Data-only constants are not cataloged.
  - Class members follow the Java rules (public and protected; undocumented constructors and accessors trimmed), minus `private`, `#private`, and `_underscored` names. A JSDoc `@private` or `@internal` tag hides any item. Overloads collapse into one entry.
- **Python public API** (`extract/python.py`; built 2026-12-10):
  - Public means no leading underscore, so dunders are out too. A module with a literal `__all__` makes exactly those module-level names public.
  - Classes are types, nested ones as `Outer.Inner`. A class based on an `Enum` type is kind `enum`, on `Protocol` kind `protocol`; base classes go on the signature line (`Status(enum.Enum)`). Each public module-level function is an entry of kind `function`, as in TypeScript.
  - Members are public methods, without `self`/`cls` in the signature. An undocumented `@property` (or `cached_property`) is a getter and is trimmed; `.setter`/`.deleter` are never listed. Overloads collapse into one entry.
  - Only direct definitions count: the module's top level and class bodies, not code under module-level `if`/`try` or functions inside functions. `.pyi` stubs are skipped.
  - Summary: the docstring's first paragraph (after `inspect.cleandoc`), then the shared first-sentence and cap rules. reST roles are flattened (`` :class:`~pkg.Foo` `` -> `Foo`) and ``` ``code`` ``` becomes `` `code` ``.
  - Checked on desert-forest (37 files, 411 entries, 0.07 s cold): 12 random entries all pointed at their `def` line with the right summary.
- **Why not JavaParser:** Java-only. tree-sitter gives one code path for every language.

### Languages, in priority order

| Phase | Language | Doc comment source |
|---|---|---|
| 1 | Java | Javadoc |
| 1 | TypeScript / TSX | TSDoc / JSDoc |
| 2 | Python (done 2026-12-10) | docstrings |
| 1 | JavaScript / JSX (ES modules; done 2026-12-10. CommonJS out of scope: Richard's JS is all under 3 years old and uses ES modules) | JSDoc |
| 3 | Go, shell | evaluated 2026-12-10, deferred (below) |

**Go and shell, evaluated 2026-12-10: deferred.** Both grammars load from the pack and parse cleanly, so cost is not the obstacle. Use is: across Richard's projects on linuxserver and macbook-air there is one Go file, and the shell code is deploy and setup scripts, about ten per repo.
- **Go** would be cheap. Exported means capitalized, and the doc comment is the run of `//` lines directly above the declaration. The one real design point: methods attach to their receiver type, which can be declared in another file of the package, while extraction and the cache work per file. That needs a merge by (package, type) at render time, or methods listed as entries of their own. Build it when there's a Go codebase to test on.
- **Shell** has no public API to catalog. Scripts are entry points, not libraries, and functions are local helpers. A map of shell functions wouldn't stop duplication the way a map of classes does. Not planned.

### Summary extraction rules

- The summary is the doc comment's first sentence: text up to the first period followed by whitespace, or up to the first block tag (`@param`, `@return`, etc.).
- HTML tags and `{@link X}` / `{@code X}` are stripped to plain text. Only real HTML tag names count as tags, so generics (`List<Card>`) survive, and code (backtick spans, `{@code}`, `{@literal}`) is literal. Inline tags are matched by brace depth (`{@code /cards/{id}}`).
- A summary is capped at 200 characters, cut at a word and ended with "…".
- If there is no doc comment, the summary is `(no summary)` and the item is counted toward coverage.
- Default scope is public and protected types and members (decided 2026-12-10). Protected counts because base-class helpers are exactly what a subclass should reuse. Private and package-private items are excluded, configurable.
- Undocumented boilerplate is trimmed (decided 2026-12-10): constructors, no-argument getters (`getX()`, `isX()`) and one-argument setters (`setX(v)`) are listed only when they have a doc comment. On toodoo this cut members from 4,910 to 2,019 and raised member coverage from 38% to 84%.
- A type's line carries its shape when there is one: record components (`Point(double x, double y)`) and type parameters (`Cache<K, V>`). Record components are not repeated as accessor members.

### Configuration: `.apropo.toml` at the repo root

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
dir = ".apropo"          # gitignored
max_index_lines = 300

[check]
min_type_coverage = 0.90  # share of public types with a summary
```

The presence of this file is what turns apropo on for a project.

### Output, written to `.apropo/` (gitignored)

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

**`apropo.json`** holds the same data, machine-readable, for tools and the search command.

**`cache/`** holds per-file content hashes, so rebuilds only re-parse changed files.

### CLI

| Command | Purpose |
|---|---|
| `apropo build [--quiet]` | Generate or refresh `.apropo/`. Incremental by default. |
| `apropo search <terms...> [-n N] [--keyword]` | Find types and methods that match a description. Ranks by vectors when an embedder is configured, otherwise by keywords. Prints the top N (default 10) with path and summary, and marks weak matches. Refreshes the map first, so it sees code written earlier in the session. |
| `apropo embed [--quiet]` | Bring the vector index up to date. The hook runs it in the background. |
| `apropo check` | Exit nonzero if coverage is below threshold, or if public types or methods added since `--base <ref>` lack summaries. For CI. See "The check" below. |
| `apropo stats` | Counts, coverage (by language and kind), and the modules with the most types missing summaries. Refreshes the map first. |
| `apropo setup` | Prefetch the tree-sitter grammars the config needs, and check the embedder (downloading the local model if that is the choice). Run once after install; the plugin runs it too. |

### Vector search (adopted 2026-12-10)

`search` ranks by embedding similarity when an embedder is configured. It uses keyword ranking for a lone identifier (`DateRangeFormatter`, `parse_date`, `Card.archive`: a lookup, not a description), for `--keyword`, and whenever vectors are unavailable. In those fallback cases it says why on stderr.

- **The user chooses the embedder, never the repo.** The choice lives in `~/.config/apropo/config.toml` (`[embedder] kind = "ollama" | "local" | "none" | "auto"`, with `[embedder.ollama]` url/model and `[embedder.local]` model), overridden by `APROPO_EMBEDDER` / `APROPO_EMBED_URL` / `APROPO_EMBED_MODEL`. A `[embedder]` table in `.apropo.toml` is a config error: a cloned repo must not be able to send its reader's code to a server it names. `auto` (the default) means `local` if `apropo[local]` is installed, else `none`.
- **Ollama:** `jina/jina-embeddings-v2-base-en` by default, the model OpenBrain uses. This is the setting on our machines (the macmini).
- **Local (embedded):** fastembed (ONNX, no PyTorch) as the optional `apropo[local]` extra. The default is `jinaai/jina-embeddings-v2-small-en` (120 MB, downloaded once to `~/.cache/apropo/models`). Chosen by measurement on linuxserver's CPU:

  | model | cold embed, toodoo | load per search | domain / outsider (top-5, MRR) |
  |---|---|---|---|
  | jina-v2-base (as Ollama) | 60 s | 0.7 s | 23/24 0.80 · 21/24 0.65 |
  | **jina-v2-small** | **9–12 s** | 0.3 s | 20/24 0.65–0.69 · 18–19/24 0.55 |
  | potion-base-8M (static) | 0.1 s | 0.03 s | 19/24 0.52 · 19/24 0.46 |
  | bge-small, granite-small | ~36 s | | ~20/24 ~0.6 · ≤16/24 |
  | snowflake-arctic xs/s | | | 9–11/24, poor |

  Any fastembed model can be set; potion is the choice for instant results on weak hardware.
- **What gets embedded:** the name as search results show it, in words (`Sprint.Status` → "sprint status"; a member carries its type: "card service archive card"), then the summary. An entry with no summary gets its signature's words instead. Measured: name alone scores 16/24 (0.42), worse than keyword search, so the summaries carry most of the meaning. Adding signatures to documented entries diluted them. Vectors are cached per entry by a hash of this text and per embedder (`.apropo/cache/vectors-<id>.npz`, float16, read with `allow_pickle=False`), so only changed entries re-embed, and switching embedders keeps both indexes.
- **Texts are sorted by length before batching.** Batches pad to their longest text, so sorting made cold embeds 2.5× faster.
- **Weak matches.** Vector search always returns *something*. "knit a scarf" scores 0.68 to 0.77 against toodoo, overlapping real matches (0.76 to 0.91), so no fixed cutoff works, and raw cosine scales differ by model anyway. At index time, 16 off-topic probe queries are run against the index, and their 90th-percentile top score becomes that index's floor. Hits below it are shown but marked `[weak match]`; if all are below, the output says there are no close matches. Labelled, not cut, so a borderline right answer isn't hidden.
- **Hook cost.** `build --quiet` checks whether the index is behind and, if so, starts `apropo embed --quiet` detached: `python -P` (so the repo isn't on `sys.path`), `start_new_session`, stderr to `.apropo/cache/embed.log` opened with `O_NOFOLLOW`, and a non-blocking `flock` so two sessions don't both embed. A search with up to 256 missing entries embeds them inline; more than that, it uses keywords and says the index is being built. Warm hook: 0.18 s with vectors on, 0.08 s off (numpy is only imported when an embedder is on).
- **Shipped-path benchmark:** `bench/search_eval.py` with `bench/toodoo-queries.json` scores the real `search` code against the configured embedder. On toodoo (3,949 entries): Ollama 23/24, MRR 0.83; local 20/24, 0.69; keyword 18/24, 0.45.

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

1. **SessionStart hook.** If `.apropo.toml` exists, run `apropo build --quiet` and print one line: `apropo: 612 types indexed (94% summarized). Before creating a new class or method, run \`apropo search <what it does>\`; overview in .apropo/INDEX.md.` If there's no config, it does nothing. It never fails the session: if grammars are missing or the build errors, it prints a one-line hint instead.
2. **Reuse rule.** *Built (2026-12-10) as part of the SessionStart hook's output, not as a user-level CLAUDE.md snippet:* it then appears only in repos that use apropo, ships and updates with the plugin, and needs no edit to anyone's CLAUDE.md. Text: `plugin/hooks/reuse-rule.md`. The original snippet:
   > Before creating a new class, interface, module, or public method, search the code map (`apropo search` or `.apropo/`) for existing code that does the same or nearly the same job. If something fits most of the need, extend or reuse it. If you create something new anyway, state in the plan which candidates you considered and why they didn't fit. Things that only look alike can stay separate; don't force a shared abstraction.
3. **`reuse-scout` subagent** (`model: haiku`; tools: Read, Grep, Glob, and the plugin's `search` MCP tool). *Built 2026-12-10.* The plan said "Bash limited to `apropo search`", but a plugin agent can't narrow Bash: `tools` takes plain tool names, and plugin agents ignore per-agent hooks and permission modes. So the plugin ships `apropo mcp`, a stdio MCP server with one `search` tool, and the agent's tools name that tool (`mcp__plugin_apropo_apropo__search`) instead of Bash. That is an enforced restriction, not an instruction. The server also lives for the whole session, so the embedder loads once. Input: a description of what's about to be built. Output: up to five candidates, each with path, summary, and one line on fit. The main model makes the final call.
4. **`/apropo-backfill` skill.** Writes missing class-level doc comments, in batches by module, for human review. This is the one-time catch-up for existing codebases.
5. **Phase 3, optional: PreToolUse hook on Write** for new source files. It runs `apropo search` on the new file's type name and feeds the candidates back before the write proceeds. It will be noisy until tuned.

### The write-time check (built 2026-12-10, experimental, off by default)

The plugin's PreToolUse hook on `Write` (`plugin/hooks/pre-write.sh`, then `apropo hook pre-write`; logic in `hook.py`). A repo turns it on with `[write_check] enabled = true`.

- **When it runs:** only for a file that doesn't exist yet, inside a configured source, in a cataloged language. The repo is the *file's*: the nearest `.apropo.toml` above its path, found lexically, provided it is the session's repo or another git worktree of it. That proviso keeps a file dropped into some other clone from switching on that clone's config; "another worktree" means listed in the session repository's own `worktrees/`, since any directory can hold a `.git` file claiming to be one. A session started in the main checkout writes into its worktrees, and on 2026-12-11 that was why the first day of the toodoo trial logged nothing: every new file went into a worktree, which the session-rooted lookup counted as outside the repo. The shell wrapper pulls `file_path` out of the payload and exits without starting Python unless that repo's `.apropo.toml` has a `[write_check]` table, because the hook fires on every Write in every session. Claude Code reads hooks at session start, so a session that predates installing or changing the hook never runs it.
- **What it asks:** the new file's public types are extracted with the map's own extractor, and each is searched by its name, summary and signature. Only vector results count: keyword scores have no calibrated floor, so without a vector index it stays quiet.
- **Fresh worktrees:** a new worktree has no vector index, and embedding toodoo takes about a minute. Vectors are keyed by their text, so it first copies what the repo's other worktrees already have (`vectors.borrow`; the worktree list is read from git's files, never by running git in a possibly hostile repo). That covered 3,840 of 3,870 entries; the other 30 were code merged since the main checkout last built. The hook then embeds a gap of up to 64 entries itself (30 took 0.63 s with Ollama, calibration included) and leaves a bigger one to the background embed, staying quiet that time. Measured end to end: a brand-new toodoo worktree, session in the main checkout, stopped a CardHider write in 1.18 s; the retry went through in 0.33 s.
- **How it speaks:** `permissionDecision: "deny"` with the candidates as the reason, once per path per session. The model sees the reason; writing the file again goes through. The docs say `additionalContext` on PreToolUse arrives alongside the tool *result*, which is after the write, too late. The hook never returns `"allow"`, which would skip the user's permission prompt. Any error is silent.
- **The noise threshold** is `hook.select_matches`. Measured on toodoo (jina-v2-base via Ollama, weak floor 0.732), cosine alone doesn't separate duplicates from neighbours. A true duplicate (CardHider vs archive) topped out at 0.861, but SlugGenerator vs share tokens reached 0.853 and WebhookRetryPolicy vs WebhookUrlPolicy 0.847, neither a duplicate. "Any non-weak hit" also fires on LunarPhase vs date utilities (0.760).
- **The rule (decided 2026-12-10):** fire only when the best hit beats the floor by at least 0.08 *and* at least two hits sit within 0.03 of it. Duplicates came back as a cluster (the same feature in several layers), neighbours as one strong hit and then a drop. On the five measured cases it stops both duplicates and lets the three others through, and those cases are now tests. Five cases is a small sample, though. The DueDateFormatter "hit" was date code in general, not the existing `formatRelativeTime`.
- **Trial log:** every check of a new cataloged file appends one JSON line to `$XDG_CACHE_HOME/apropo/write-check.jsonl` (per user, so worktrees share it and it outlives them). Each line records the repo, session, path, outcome and the candidates with their scores. The outcome is `quiet`, `stopped` (denied with candidates) or `retried` (written again after a stop, so the model looked and went ahead). Acceptance still to do: a week on toodoo (restarted 2026-12-11, once the worktree fix above landed), judging each logged firing as useful or noise, and tuning the three constants (`MIN_MARGIN`, `CLUSTER`, `MIN_AGREEING`) from that.

### The check (built 2026-12-10)

- **Coverage:** type coverage must reach `[check] min_type_coverage` (default 0.90). The verdict uses the percentage as shown, so 89.99% doesn't "fail a 90% minimum". For an existing codebase, set the minimum to today's level and raise it as the backfill goes; a gate that fails every pull request from day one gets switched off.
- **New code** (`--base <ref>`): every public type *and method* added since the merge base with `<ref>` needs a summary. The spec first said types only, but methods are most of what search finds, and new code is cheap to document. Trimmed boilerplate (getters, setters, constructors, and now undocumented `@Override` methods) is not in the map, so it is never flagged.
- **"Added" is by identity, not by changed lines.** Each changed file's catalog at the merge base is compared with its catalog now, keyed by module, type and member. Editing an undocumented method doesn't make it new. Moving doesn't either: a type, or a method with the same name and signature, that existed anywhere in the base versions of the changed or deleted files is not new, so splitting a file passes. Untracked files count, so it works before a commit. Paths are relative to the config root (`git diff --relative`), so a `.apropo.toml` below the top of a monorepo works.
- **Fails closed:** a file that can't be parsed fails the check. A gate that skipped it would pass code it never read. An unknown base ref is a usage error (exit 2) that says to fetch full history in CI.
- **GitHub Actions:** under `GITHUB_ACTIONS=true` each finding is also printed as an `::error file=…,line=…` annotation, so it shows on the pull request's diff.
- **Measured on toodoo:** 1.3 s for `check --base HEAD~40`. Trimming undocumented overrides cut that run's findings from 137 to 114. The `HEAD~5` run flagged 61 MCP tools that one commit moved from an unexported object into exported ones: new public API by the rule, and undocumented by doc comment, though each carries its description as a string argument (`tool("Return the Toodoo user…", …)`). Fixed by reading wrapper-call descriptions (open question 4, decided): 6 findings remain.

## Milestones

**M1: Generator (Java + TypeScript)**
- tree-sitter extraction, summary rules, config, `build`, `search`, `stats`
- Incremental cache
- Tests: fixture repos per language; golden-file output tests
- Run against toodoo. Acceptance: meets performance targets; INDEX.md under 300 lines; spot-check of 20 random entries shows correct summaries.

**M2: Claude Code plugin**
- SessionStart hook, CLAUDE.md snippet, `reuse-scout` agent
- Acceptance: in a fresh toodoo session, asking for a feature that overlaps existing code produces a plan naming the existing code.
- **Result, 2026-12-10: passes, but doesn't discriminate.** Three requests whose code already exists (hide/restore a card → archive; nightly digest of unread notifications → `EmailDigestService`; show a card's creation time → `formatDateTime`), each run headless and read-only, with the plugin and in a clean control directory without `.apropo/`. (The first control could `ls` the map and read it, so it was redone.) All six plans named and reused the existing code. Opus finds these unaided in toodoo, because the names are predictable and it greps hard. With the plugin, runs took fewer turns and cost 4–23% less in all three pairs: 10 vs 12 turns, 9 vs 11, and 19 vs 24, with one run per pair. The first plugin runs read `INDEX.md` by hand because the hook line said "Check .apropo/INDEX.md". After the line was changed to lead with `apropo search <what it does>`, the next run searched straight away. No run used `reuse-scout`; Opus searched directly.
- **Open:** a test that shows apropo's value needs harder conditions: a weaker model (Sonnet or Haiku doing the work), code whose names aren't guessable, or a larger codebase.

**M3: Coverage and CI**
- `apropo check` with `--base` *(built 2026-12-10)*
- `/apropo-backfill` skill; run on toodoo until coverage is 90% or higher
- Example CI step for GitHub Actions

**M4: Breadth**
- Python support; PreToolUse hook; README and install docs good enough for someone else to use

## Risks

- **Stale or wrong summaries.** The map is only as honest as the doc comments. Mitigated by `check` in CI and a review of backfill output.
- **Wrong abstractions.** An aggressive reuse rule pushes the model to merge things that should stay apart. The rule text explicitly allows "different on purpose."
- **Noise.** A big index costs context. That's why the index is capped and detail lives in per-module files the model opens on demand.
- **Haiku misses.** The scout will miss subtle semantic matches. The periodic sweep, run on a stronger model, is the backstop.

## Open questions

1. ~~Final name.~~ **Decided 2026-12-10 (Richard): `apropo`**, a nod to Unix `apropos` (find by description), which is what search does. The working name `codemap` was taken on PyPI (an unrelated docs generator) and npm. `apropo` was free on PyPI, npm, Homebrew and Ubuntu, with no same-name GitHub project of note.
2. ~~Public or private repo, and license.~~ Decided: GPL-3.0. Public since 2026-12-10.
3. Should `search` use embeddings later, or is keyword ranking enough? Start with keywords and measure.
   **Measured 2026-12-10:** 24 queries phrased as an assistant describes code it is about to write (e.g. "hide a card from the board without deleting it" → `archiveCard`), each with known right answers in toodoo. Embeddings: `jina-embeddings-v2-base-en` on the macmini's Ollama (the model OpenBrain uses), one vector per entry from its name split into words plus its summary.

   | | right answer in top 5 | MRR |
   |---|---|---|
   | keyword (current) | 18/24 | 0.46 |
   | vectors | 23/24 | 0.80 |
   | hybrid, reciprocal rank fusion | 20/24 | 0.72 |

   With outsider wording ("task" for card, "iteration" for sprint), all three drop: 16, 21 and 18 of 24. Vectors win on paraphrase, which is exactly the duplication case: the would-be duplicate is described in different words from the existing code. Plain RRF *loses* to vectors alone, because on paraphrased queries keyword search's top 5 is mostly noise and RRF gives it an equal vote. Costs: 37 s to embed all 3,709 entries cold over the LAN (incremental after that, cached per entry by text hash), 62 ms to embed a query. **Decided 2026-12-10:** adopt, with Ollama for us and a local model for everyone else, the user's choice. See "Vector search" under Architecture.
4. ~~**Wrapper-call descriptions (TS/JS).**~~ **Decided 2026-12-10 (Richard):** read the description if it is there. With no doc comment, a function wrapped in a call (`tool("Return the user…", {}, fn)`, `export const h = withAuth("…", fn)`) takes as its summary the longest string argument that has a function argument after it. Strings may be `+`-joined; a template with `${}` doesn't count. On toodoo this documented all 58 MCP tools and cut `check --base HEAD~5` from 64 findings to 6.
