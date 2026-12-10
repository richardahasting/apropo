"""Helpers shared by the tree-sitter extractors."""

from __future__ import annotations

from functools import lru_cache

import tree_sitter
import tree_sitter_language_pack

from .doc import is_doc_comment, summarize

COMMENT_TYPES = {"comment", "block_comment", "line_comment"}


@lru_cache(maxsize=None)
def parser_for(grammar: str) -> tree_sitter.Parser:
    return tree_sitter.Parser(tree_sitter_language_pack.get_language(grammar))


def text(node: tree_sitter.Node | None, src: bytes) -> str:
    if node is None:
        return ""
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def doc_summary(node: tree_sitter.Node, src: bytes) -> str | None:
    """Summary from the doc comment immediately preceding ``node``, if any.

    Plain ``//`` comments between the doc comment and the declaration are skipped.
    A blank line or two between them is tolerated; anything else breaks the link.
    """
    prev = node.prev_sibling
    anchor_row = node.start_point.row
    while prev is not None and prev.type in COMMENT_TYPES:
        body = text(prev, src)
        if anchor_row - prev.end_point.row > 2:
            return None
        if is_doc_comment(body):
            return summarize(body)
        if not body.startswith("//"):
            return None
        anchor_row = prev.start_point.row
        prev = prev.prev_sibling
    return None


def line_of(node: tree_sitter.Node) -> int:
    return node.start_point.row + 1
