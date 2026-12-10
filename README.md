# codemap
Give your AI coding assistant a map of the code it already wrote. codemap builds a compact, always-current catalog of a codebase's classes and methods from their own doc comments, so new work reuses what exists instead of quietly duplicating it. Multi-language, built on tree-sitter, with a Claude Code plugin.

## Status

Milestone 1 (the generator, for Java and TypeScript) is in progress. The Claude Code plugin is milestone 2. See [SPEC.md](SPEC.md) for the full design and [docs/decisions](docs/decisions) for why it's built this way.

## Install

Requires Python 3.11 or newer.

```bash
pipx install git+https://github.com/richardahasting/codemap
# or: uv tool install git+https://github.com/richardahasting/codemap
```

The first build downloads the tree-sitter grammars it needs and caches them.

## Configure

Add a `.codemap.toml` at the root of your repo:

```toml
[project]
name = "toodoo"

[[source]]
path = "toodoo-core/src/main/java"
language = "java"

[[source]]
path = "toodoo-web/src"
language = "typescript"
exclude = ["**/__generated__/**"]   # optional, added to the defaults

[output]
dir = ".codemap"          # default
max_index_lines = 300     # default

[extract]
include_private = false   # default: public types and methods only
```

Languages: `java`, `typescript` (`.ts`, `.tsx`, `.mts`, `.cts`).

TypeScript sources skip tests by default: `*.test.ts(x)`, `*.spec.ts(x)`, `__tests__/`, `test/`, `tests/`, `node_modules/`, `dist/`, `build/`, and `*.d.ts`.

The output directory writes its own `.gitignore`, so nothing generated is ever committed. That's deliberate: a committed map would conflict on every branch.

## Use

```bash
codemap build            # generate or refresh .codemap/ (incremental)
codemap build --full     # ignore the cache
codemap build --quiet    # print nothing unless something is wrong
codemap search date format
codemap search --json -n 5 api key
codemap stats            # counts, coverage, least-documented modules
```

Commands find `.codemap.toml` by walking up from the current directory, or take `--root DIR`.

## What it produces

`.codemap/INDEX.md` has one line per package or folder:

```
# toodoo code map

Generated 2026-12-10 08:30 by codemap 0.1.0. 1434 symbols in 31 modules, 77% summarized.
Open a module file for details, or run `codemap search <terms>`.

- com.toodoo.dto (72 symbols, 96% summarized) → modules/com-toodoo-dto.md
- toodoo-web/src/utils (132 symbols, 79% summarized) → modules/toodoo-web-src-utils.md
```

`.codemap/modules/*.md` has one entry per public type, function, or component, with its public methods:

```
### class ApiKeyController — toodoo-core/src/main/java/com/toodoo/controller/ApiKeyController.java:39
Manage a user's ApiKeys — long-lived, revocable credentials for programmatic access (e.g. the MCP server).
- `create(CreateApiKeyRequest request): ResponseEntity<CreatedApiKey>` — Mint a new API key for the authenticated user.
- `revoke(Long id, User user): ResponseEntity<Void>` — Revoke one of the authenticated user's keys.
```

`.codemap/codemap.json` has the same data for tools.

### What counts as a summary

The first sentence of the doc comment (`/** ... */`) directly above the declaration: text up to the first period followed by a space, stopping at block tags like `@param`. `{@link}` and `{@code}` become plain text and HTML is stripped. No doc comment means `(no summary)`.

### What's included

- **Java:** public classes, interfaces, enums, records, and annotations, including public nested types; their public methods, and interface methods that aren't private. Undocumented getters, setters, `equals`, `hashCode`, and `toString` are left out as noise. Constructors are left out.
- **TypeScript:** exported functions, classes, interfaces, type aliases, enums, and constants. Capitalized functions in `.tsx` files are labeled components. Public class methods are listed; private, protected, `#private` members and constructors are not.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
pytest
UPDATE_GOLDEN=1 pytest tests/test_build.py   # after an intended output change; review the diff
```

## License

GPL-3.0. See [LICENSE](LICENSE).
