# apropo
Give your AI coding assistant a map of the code it already wrote. apropo builds a compact, always-current catalog of a codebase's classes and methods from their own doc comments, so new work reuses what exists instead of quietly duplicating it. Multi-language, built on tree-sitter, with a Claude Code plugin.

Languages: Java, TypeScript (and TSX), JavaScript (ES modules), Python.

## Quick start

```bash
pipx install 'apropo[local] @ git+https://github.com/richardahasting/apropo'
cd your-repo
cat > .apropo.toml <<'TOML'
[project]
name = "myapp"

[[source]]
path = "src"
language = "python"        # java, typescript, javascript or python
TOML
apropo setup                       # downloads the grammars, checks the embedder
apropo build                       # writes .apropo/ (and adds its own .gitignore)
apropo search parse a date string  # find existing code by what it does
apropo stats                       # how much of the code has a summary
```

Then install the Claude Code plugin (below) so every session in this repo starts with the map and searches it before writing new code. Without `[local]`, apropo installs smaller and searches by keyword, or by vector through Ollama (see "Vector search").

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

## Install

1. **The CLI** (Python 3.11+): `pipx install 'apropo[local] @ git+https://github.com/richardahasting/apropo'`, or from a clone, `pip install -e '.[local]'`. `[local]` adds the embedded model for vector search; leave it off to use Ollama or keywords only.

2. **The Claude Code plugin**: a session-start hook, the reuse rule, the `reuse-scout` agent, a `search` MCP tool, and the `/apropo-backfill` skill.

   ```
   /plugin install apropo --marketplace richardahasting/apropo
   ```

   (On Claude Code before 2.1.275: `/plugin marketplace add richardahasting/apropo`, then `/plugin install apropo@apropo`.)

3. **Turn it on for a repo** by adding `.apropo.toml` at its root (see "Configuration"), then run `apropo setup` once and `apropo build`. In repos without this file, apropo and the plugin do nothing.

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
| `[write_check] enabled` | Experimental. With the plugin, when Claude is about to create a new source file, search the map for each public type in it and, if existing code looks like it does the same job, stop the write once and show the candidates. Writing the file again goes through. Needs a vector index; without one it stays quiet. |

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
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0            # check --base needs the history back to the merge base
      - uses: actions/setup-python@v5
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

## FAQ

**Why not just use ctags?** ctags finds a symbol when you already know its name. An assistant about to write `formatDuration` doesn't know that `humanizeElapsed` exists. apropo pairs every public name with what it does, in the code's own words, and searches by meaning. It also leaves out private code and boilerplate, so the whole map fits in a session's context.

**Why not commit the map?** It's derived from the code, so a committed copy would go stale or conflict on every branch. Rebuilding is cheap: on a 3,900-entry codebase a cold build takes 0.2 s and a no-change build 0.07 s, and the plugin runs it at every session start.

**Why doc comments, not AI-written summaries?** Doc comments are reviewed with the code, versioned with it, and read by humans too. A summary generated at map time would cost tokens on every build and could drift from what the code says. When doc comments are missing, `/apropo-backfill` drafts them into the source, where they get reviewed like any other change.

**Does my code leave my machine?** Only if you configure an embedder that runs elsewhere, such as Ollama on another host. A repo's `.apropo.toml` can't choose the embedder. Keyword search and the `local` embedder never send anything anywhere.

**What about other assistants?** The map is plain Markdown and JSON, and `apropo search` is a CLI, so any assistant that can read files or run commands can use them. The plugin is Claude Code's integration.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security issues: [SECURITY.md](SECURITY.md).
