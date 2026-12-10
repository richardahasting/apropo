# Prior-art review: Aider's repo map

*Reviewed 2026-12-10 against Aider `main` @ 5dc9490 (2026-05-22). Source: `aider/repomap.py` (867 lines), `aider/queries/**/*-tags.scm`, `aider/website/docs/repomap.md`.*

## Verdict

**Build our own, borrowing a few ideas.** Don't fork or wrap Aider. Aider's repo map does a different job from codemap. It gives a ranked, token-budgeted *excerpt of source lines* that are relevant to the files in the current chat. codemap needs a *complete catalog* of public API with *doc-comment summaries*, which an assistant searches before writing new code. The pieces codemap needs most (doc comments, visibility, a complete persisted catalog) are exactly what Aider leaves out.

## How Aider's repo map works

1. **Tag extraction:** tree-sitter parses each file and runs a per-language `*-tags.scm` query. Each capture becomes a `Tag(rel_fname, fname, line, name, kind)`, where `kind` is `def` or `ref`. For languages whose query captures only definitions, Pygments fills in the references.
2. **Cache:** tags per file are stored in `diskcache` (SQLite) under `.aider.tags.cache.v4/`, keyed by path and invalidated by **mtime**.
3. **Ranking:** a `networkx` MultiDiGraph is built with one node per file and an edge from a file that references an identifier to the file that defines it. Personalized **PageRank** then runs, with files in the chat and identifiers the user mentioned boosted. Rank flows out along the edges onto `(file, identifier)` definitions.
4. **Fitting to the budget:** a binary search over the ranked tag list finds the largest prefix whose rendered output fits `map_tokens` (default 1024, multiplied by 8 when no files are in the chat), within 15%.
5. **Rendering:** `grep_ast.TreeContext` prints the definition lines with their enclosing scopes and `⋮...` elisions, so the output is raw signatures in context.

## Gaps for codemap's goals

| codemap needs | Aider |
|---|---|
| A one-line summary from the doc comment | **Ignores doc comments.** `Tag` has no doc field. The JS and Go queries capture `@doc`, but `get_tags_raw` throws away every capture except `name.definition.*` and `name.reference.*`. |
| Public items only | **No visibility handling.** Private methods are tagged like public ones. |
| A complete, persisted catalog plus `search` | **A per-request excerpt** built in memory, chosen by relevance to the chat. There's no persisted catalog and no search. |
| Java: classes, interfaces, enums, records, methods | The Java query covers classes, interfaces and methods. **No enums, records or constructors.** |
| TypeScript and TSX | TypeScript falls back to the older `tree-sitter-languages` query set. **No TSX query.** |
| Standalone CLI | `RepoMap` depends on Aider's `io`, `main_model.token_count`, `Spinner` and `special`. Using it alone means installing all of `aider-chat`. |

## Worth borrowing

- **Identifier weighting** (`get_ranked_tags`, lines 489-499): long camelCase or snake_case names count ×10, names starting with `_` count ×0.1, and names defined in more than 5 files count ×0.1. These are cheap, proven heuristics for ranking `codemap search` results.
- **Square-root damping of reference counts**, so heavily used names don't swamp everything else. If we ever add "used by N files" as a ranking signal, this applies.
- **A cache that falls back instead of failing.** Aider had SQLite cache corruption in the field (issues #1308 and #1536) and now falls back to an in-memory dict. Lesson: make codemap's `cache/` plain JSON that can be thrown away and rebuilt. A corrupt cache should trigger a cold rebuild, never an error, especially inside a SessionStart hook.
- **Truncating long lines** (100 characters) to defend against minified or generated files. Our `exclude` globs cover most of this, but a size or line-length guard is cheap.

## Spike: the parsing stack

I installed `tree-sitter-language-pack` (now **2.1.0**, MIT) with `tree-sitter` 0.27.0 in a scratch venv and ran it on small Java and TypeScript fixtures. Findings:

1. **Version 2.x is a different API from what Aider and most tutorials use.** `get_parser()` is gone. `get_language(name)` still returns a standard `tree_sitter.Language`, so `tree_sitter.Parser(get_language("java"))` works. **Pin the version.**
2. **Grammars download at first use** into `~/.cache/tree-sitter-language-pack/v2.1.0/` (about 25 MB after fetching Java and TypeScript, with a download lock and a manifest). The first Java parse took about 1.25 s, including the download. That means:
   - The first run needs network access. A SessionStart hook on a machine that's offline or blocks the network will fail the first time.
   - codemap needs a prefetch step at install, something like `codemap setup` that fetches the grammars a config names, and the hook must fail quietly when grammars are missing.
3. **The pack's own `process()` extractor isn't good enough to wrap.** It returns `StructureItem`s with `name`, `signature`, `visibility`, `doc_comment` and `children`, which looks like exactly what we want. In practice:
   - **Java:** `doc_comment` was `None` for every Javadoc'd class and method, `visibility` was always `None`, and a nested `record` was missing.
   - **TypeScript:** it found a doc comment only on a non-exported class method. Every `export`ed class, function, const and interface came back with `doc_comment=None`.
4. **Doing it by hand with raw tree-sitter works.** Looking at `prev_sibling`:
   - **Java:** the Javadoc `block_comment` is the immediate previous sibling of `class_declaration`, `method_declaration` and `record_declaration`, even with annotations, because annotations sit inside the declaration's `modifiers`. A `line_comment` in the same position must not count as a doc comment, so accept only `/**`.
   - **TypeScript:** for exported items the doc `comment` is the previous sibling of the **`export_statement`**, not of the declaration inside it. The declaration's previous sibling is the `export` keyword. That's almost certainly why the pack's extractor misses them. Rule: if the parent is an `export_statement`, look for the comment before the parent.

These two adjacency rules belong in codemap's extraction code and in its fixture tests. Each language gets a small hand-written walker that knows its declaration node types, how it marks visibility and where its doc comments sit. tree-sitter queries alone can't express "previous sibling, unless wrapped in export," and visibility rules differ by language anyway.

## Licensing

Aider is Apache-2.0, which may be incorporated into a GPL-3.0 work (the compatibility runs one way only). So borrowing small pieces of code is allowed, with attribution in a NOTICE file. The ideas above don't need any code copied. tree-sitter-language-pack is MIT.

## Remaining prior art

universal-ctags and Javadoc/TypeDoc are still to be reviewed. SPEC.md already notes their main limits: ctags has no doc summaries, and Javadoc/TypeDoc output is far too large. Since the decision here is "build," the open question for them is narrower: are they useful as a *cross-check* when testing extraction on toodoo (does our type count match theirs)?
