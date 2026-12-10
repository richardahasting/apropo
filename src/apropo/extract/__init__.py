"""Language extractors: parsed file in, ``TypeEntry`` list out.

``extract_file`` is the unit of work a build worker process runs, and the unit
the per-file cache stores. It must stay a top-level function taking and
returning plain, picklable values.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import tree_sitter
import tree_sitter_language_pack as tslp

from apropo.extract.ecmascript import extract_ecmascript
from apropo.extract.java import extract_java
from apropo.extract.python import extract_python
from apropo.model import TypeEntry

Extractor = Callable[[tree_sitter.Node, str], list[TypeEntry]]

# config language -> extractor
EXTRACTORS: dict[str, Extractor] = {
    "java": extract_java,
    "typescript": extract_ecmascript,
    "javascript": extract_ecmascript,
    "python": extract_python,
}

# config language -> {file suffix: tree-sitter grammar name}
GRAMMARS: dict[str, dict[str, str]] = {
    "java": {".java": "java"},
    "typescript": {".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "tsx"},
    "javascript": {".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript"},
    "python": {".py": "python"},  # not .pyi: stubs describe code that lives elsewhere
}

# Declaration files describe code that lives elsewhere (usually a dependency).
_SKIPPED_SUFFIXES = (".d.ts", ".d.mts", ".d.cts")

# One Parser per grammar per process. Parsers are cheap to reuse and are never
# shared across processes (each worker builds its own on first use).
_parsers: dict[str, tree_sitter.Parser] = {}


def grammar_for(language: str, path: Path | str) -> str | None:
    """The grammar to parse ``path`` with, or None if the language doesn't cover it."""
    name = os.path.basename(path)  # string ops: this runs once per file on every build
    if name.endswith(_SKIPPED_SUFFIXES):
        return None
    return GRAMMARS[language].get(os.path.splitext(name)[1])


class GrammarUnavailable(Exception):
    """A tree-sitter grammar could not be loaded (usually: not downloaded, and offline)."""


def _parser(grammar: str) -> tree_sitter.Parser:
    parser = _parsers.get(grammar)
    if parser is None:
        try:
            language = tslp.get_language(grammar)
        except Exception as e:  # the pack raises several download/load error types
            raise GrammarUnavailable(f"grammar '{grammar}' is not available: {e}") from e
        parser = _parsers[grammar] = tree_sitter.Parser(language)
    return parser


def load_grammars(languages: set[str] | frozenset[str]) -> list[str]:
    """Load (downloading if needed) every grammar the given config languages use.

    Called in the parent before any worker starts, so a missing grammar fails
    once, early, with a clear message, and workers never race to download.
    Returns the grammar names loaded.
    """
    grammars = sorted({g for lang in languages for g in GRAMMARS[lang].values()})
    for grammar in grammars:
        _parser(grammar)
    return grammars


def extract_source(language: str, grammar: str, source: bytes, rel_path: str) -> list[TypeEntry]:
    """Parse ``source`` and return its cataloged types."""
    tree = _parser(grammar).parse(source)
    return EXTRACTORS[language](tree.root_node, rel_path)


def extract_file(language: str, path: Path, rel_path: str) -> list[TypeEntry]:
    """Read, parse, and extract one file. Returns [] for files the language doesn't cover."""
    grammar = grammar_for(language, path)
    if grammar is None:
        return []
    return extract_source(language, grammar, path.read_bytes(), rel_path)
