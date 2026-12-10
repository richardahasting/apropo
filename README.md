# codemap
Give your AI coding assistant a map of the code it already wrote. codemap builds a compact, always-current catalog of a codebase's classes and methods from their own doc comments, so new work reuses what exists instead of quietly duplicating it. Multi-language, built on tree-sitter, with a Claude Code plugin.

## Status

Working prototype (M2): the CLI for Java, TypeScript and JavaScript, plus a Claude Code plugin. See [SPEC.md](SPEC.md) for the design, milestones, and open questions.

## Install

1. **The CLI** (Python 3.11+), from a clone:

   ```bash
   pip install -e '.[local]'     # [local] adds the embedded model for vector search; leave it off to use Ollama or keywords only
   ```

   Or with pipx: `pipx install 'codemap[local] @ git+https://github.com/richardahasting/codemap'`.

2. **The Claude Code plugin**: a session-start hook, the reuse rule, the `reuse-scout` agent, a `search` MCP tool, and the `/codemap-backfill` skill.

   ```
   /plugin install codemap --marketplace richardahasting/codemap
   ```

   (On Claude Code before 2.1.275: `/plugin marketplace add richardahasting/codemap`, then `/plugin install codemap@codemap`.)

3. **Turn it on for a repo** by adding `.codemap.toml` at its root:

   ```toml
   [project]
   name = "myapp"

   [[source]]
   path = "src/main/java"
   language = "java"          # java, typescript (also .tsx) or javascript

   [[source]]
   path = "web/src"
   language = "typescript"
   exclude = ["**/*.test.ts", "**/__generated__/**"]
   ```

   Then run `codemap setup` once (downloads the grammars and checks the embedder) and `codemap build`. In repos without this file, codemap and the plugin do nothing.

## Vector search

`codemap search` ranks by meaning when an embedder is configured. You choose it in `~/.config/codemap/config.toml` (never in the repo):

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
| `codemap build [--quiet]` | Refresh `.codemap/` (incremental). `--quiet` is the hook mode. |
| `codemap search <words> [-n N] [--keyword]` | Find existing types and methods by what they do. |
| `codemap check [--base REF]` | CI gate: fail if type coverage is below `[check] min_type_coverage`, or if public types or methods added since the merge base with REF have no summary. |
| `codemap stats` | Coverage by language, kind and module; vector index status. |
| `codemap embed` | Bring the vector index up to date (the hook does this in the background). |
| `codemap setup` | Download grammars and check the embedder. |
| `codemap mcp` | The plugin's MCP server (stdio). |

## CI

```yaml
# .github/workflows/codemap.yml
name: codemap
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
      - run: pip install 'codemap @ git+https://github.com/richardahasting/codemap'
      - run: codemap setup && codemap check --base origin/${{ github.base_ref }}
```

Findings show as annotations on the pull request's diff. For an existing codebase, start `[check] min_type_coverage` at today's level (`codemap stats` shows it) and raise it as coverage grows.
