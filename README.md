# codemap
Give your AI coding assistant a map of the code it already wrote. codemap builds a compact, always-current catalog of a codebase's classes and methods from their own doc comments, so new work reuses what exists instead of quietly duplicating it. Multi-language, built on tree-sitter, with a Claude Code plugin.

## Status

Working prototype: `build`, `search` (vector or keyword), `embed`, `stats`, `setup` for Java, TypeScript and JavaScript. See [SPEC.md](SPEC.md) for the design, milestones, and open questions.
