# apropo
Give your AI coding assistant a map of the code it already wrote. apropo builds a compact, always-current catalog of a codebase's classes and methods from their own doc comments, so new work reuses what exists instead of quietly duplicating it. Multi-language, built on tree-sitter, with a Claude Code plugin.

## Status

Working prototype (M2): the CLI for Java, TypeScript and JavaScript, plus a Claude Code plugin. See [SPEC.md](SPEC.md) for the design, milestones, and open questions.

## Install

1. **The CLI** (Python 3.11+), from a clone:

   ```bash
   pip install -e '.[local]'     # [local] adds the embedded model for vector search; leave it off to use Ollama or keywords only
   ```

   Or with pipx: `pipx install 'apropo[local] @ git+https://github.com/richardahasting/apropo'`.

2. **The Claude Code plugin**: a session-start hook, the reuse rule, the `reuse-scout` agent, a `search` MCP tool, and the `/apropo-backfill` skill.

   ```
   /plugin install apropo --marketplace richardahasting/apropo
   ```

   (On Claude Code before 2.1.275: `/plugin marketplace add richardahasting/apropo`, then `/plugin install apropo@apropo`.)

3. **Turn it on for a repo** by adding `.apropo.toml` at its root:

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

   Then run `apropo setup` once (downloads the grammars and checks the embedder) and `apropo build`. In repos without this file, apropo and the plugin do nothing.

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
