# Contributing to apropo

Thanks for looking. apropo is small and opinionated; issues describing a real miss (code the map should have surfaced, or a summary that came out wrong) are the most useful contribution.

## Setup

```bash
git clone https://github.com/richardahasting/apropo && cd apropo
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/python -m pytest -q
```

Tests use real tree-sitter parses and real git repos in temp dirs; they never call an embedder.

## Where things live

- `extract/<language>.py`: one parsed file in, a list of `TypeEntry` out. Each language has a fixture tree under `tests/fixtures/<language>/` and a golden file. After an intended change, regenerate with `APROPO_UPDATE_GOLDEN=1 .venv/bin/python -m pytest -q` and read the diff before committing it.
- `summary.py`: the shared first-sentence rules. A summary cut short by an abbreviation means adding it to `ABBREVIATIONS`, with a test.
- `build.py`, `render.py`: discovery, the cache, the outputs. `search.py`, `check.py`, `stats.py` read `apropo.json`.
- `plugin/`: the Claude Code plugin. Validate with `claude plugin validate .` and try it with `claude --plugin-dir ./plugin`.

[SPEC.md](SPEC.md) is the design: read the relevant section before changing behavior, and update it when you decide something new.

## Adding a language

1. Check that `tree-sitter-language-pack` has the grammar.
2. Write `extract/<language>.py` following an existing extractor, and register it in `extract/__init__.py` (`EXTRACTORS`, `GRAMMARS`) and `config.SUPPORTED_LANGUAGES`.
3. Add a fixture tree with a golden file plus targeted tests for the public-API and summary rules.
4. Try it on a real project and spot-check entries against the source.

## Ground rules

- Speed is a requirement: `build` runs at every session start. Measure before and after anything on that path.
- A repo's config is untrusted input (apropo runs automatically when a session opens): no paths outside the repo, no repo-chosen network destinations, nothing executed from the repo.
- New public functions and classes in apropo itself need a doc comment, like everywhere else.

By contributing you agree your work is licensed under the GPL-3.0, as the rest of the project.
