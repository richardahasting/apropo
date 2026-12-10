"""Language extractors: parsed file in, ``TypeEntry`` list out.

``extract_file`` is the unit of work a build worker process runs, and the unit
the per-file cache stores. It must stay a top-level function taking and
returning plain, picklable values.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import tree_sitter
import tree_sitter_language_pack as tslp

from codemap.extract.java import extract_java
from codemap.model import TypeEntry

Extractor = Callable[[tree_sitter.Node, str], list[TypeEntry]]

# config language -> extractor
EXTRACTORS: dict[str, Extractor] = {
    "java": extract_java,
}

# config language -> {file suffix: tree-sitter grammar name}
GRAMMARS: dict[str, dict[str, str]] = {
    "java": {".java": "java"},
}

# One Parser per grammar per process. Parsers are cheap to reuse and are never
# shared across processes (each worker builds its own on first use).
_parsers: dict[str, tree_sitter.Parser] = {}


def grammar_for(language: str, path: Path | str) -> str | None:
    """The grammar to parse ``path`` with, or None if the language doesn't cover it."""
    return GRAMMARS[language].get(Path(path).suffix)


def _parser(grammar: str) -> tree_sitter.Parser:
    parser = _parsers.get(grammar)
    if parser is None:
        parser = _parsers[grammar] = tree_sitter.Parser(tslp.get_language(grammar))
    return parser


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
