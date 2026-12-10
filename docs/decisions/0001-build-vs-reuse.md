# 0001: Build codemap rather than reuse an existing map

Date: 2026-12-10. Status: accepted.

## Question

Before writing codemap, is there an existing tool that already gives an AI coding session a cheap, complete answer to "does something that does this already exist?"

## What we looked at

**Aider's repo map.** The closest idea. Aider parses the repo with tree-sitter (using the `tags.scm` queries from each grammar), builds a graph of files linked by references, ranks it, and sends the top-ranked signatures to the model within a token budget (`--map-tokens`, default 1k). Its output is file paths with indented class and method signatures and elided bodies.

It differs from what codemap needs in three ways:

- **It is a relevance-ranked excerpt, not a catalog.** It shows the most-referenced identifiers that fit the budget. A small helper that nobody calls yet, which is exactly the thing a reuse check needs to find, is the first thing a ranked excerpt drops.
- **No purpose text.** It shows signatures, not doc comments. A name alone often does not say what a thing is for; the doc comment's first sentence usually does.
- **It lives inside Aider.** It is built for Aider's chat loop, not as a standalone command another tool or a Claude Code hook can call.

**universal-ctags.** Fast and covers many languages, but produces symbols without summaries, in a format meant for editors.

**Javadoc and TypeDoc (with typedoc-plugin-markdown).** The right source data (doc comments), but they produce documentation sites: one large page per type with navigation and inherited members. Converted to markdown, that is far too much for a model to read on every request.

## Decision

Build codemap, borrowing Aider's foundation: tree-sitter for parsing, so one code path serves every language. Unlike Aider, codemap:

- lists every public building block, not a ranked subset;
- carries each item's doc-comment summary;
- splits output into a small index plus per-module files, so a session reads only what it needs;
- runs as a standalone CLI that hooks and CI can call.

## Consequences

- The quality of the map depends on the quality of doc comments. M3 (`codemap check` and the backfill skill) exists for that reason.
- We take on maintaining per-language extraction rules. tree-sitter keeps that to one small module per language.
- If Aider's map later grows summaries and a standalone mode, revisit this.
