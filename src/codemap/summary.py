"""Turn a raw doc comment into a one-line summary.

Pipeline (``summarize``):
    raw comment text
      -> clean_doc_comment   strip /** */ and leading '*' gutters, keep line breaks
      -> cut_block_tags      drop everything from the first @param/@return/... line
      -> strip_markup        {@link X} -> X, {@code X} -> X, HTML tags and entities
      -> collapse whitespace into single spaces
      -> first_sentence      the one-line summary
"""

from __future__ import annotations

import html
import re

_BLOCK_TAG_LINE = re.compile(r"^\s*@\w+")
# {@link Foo#bar(int) label}, {@linkplain ...}, {@code x}, {@literal x}, {@value X}
_INLINE_TAG = re.compile(r"\{@(\w+)\s*([^}]*)\}")
_HTML_TAG = re.compile(r"</?[a-zA-Z][^>]*>")
_WHITESPACE = re.compile(r"\s+")

# Abbreviations whose trailing ". " must not end the summary sentence. Written
# without the final period. This list is meant to grow: when a real summary is
# cut short by an abbreviation, add it here and add a case to
# tests/test_summary.py::test_first_sentence. (Decision 2026-12-10.)
ABBREVIATIONS = ("e.g", "i.e", "etc", "vs")

# A period followed by whitespace: a candidate sentence end.
_SENTENCE_END = re.compile(r"\.(?=\s)")
# True when the text *before* a candidate period ends in a listed abbreviation,
# as a whole word ("vs" matches, "pvs" does not).
_ENDS_IN_ABBREVIATION = re.compile(
    r"(?:^|[\s(,])(?:" + "|".join(re.escape(a) for a in ABBREVIATIONS) + r")$",
    re.IGNORECASE,
)


def clean_doc_comment(raw: str) -> str:
    """Strip comment delimiters and the leading ``*`` gutter from each line."""
    text = raw.strip()
    if text.startswith("/**"):
        text = text[3:]
    elif text.startswith("/*"):
        text = text[2:]
    if text.endswith("*/"):
        text = text[:-2]
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("*"):
            stripped = stripped[1:].lstrip()
        lines.append(stripped)
    return "\n".join(lines).strip()


def cut_block_tags(text: str) -> str:
    """Keep only the description: stop at the first line starting with a block tag."""
    kept = []
    for line in text.splitlines():
        if _BLOCK_TAG_LINE.match(line):
            break
        kept.append(line)
    return "\n".join(kept).strip()


def _render_inline_tag(match: re.Match[str]) -> str:
    tag, body = match.group(1), match.group(2).strip()
    if tag in ("link", "linkplain"):
        # "{@link Foo#bar(int) the bar method}" -> "the bar method"
        # "{@link Foo#bar(int)}"                -> "Foo.bar(int)"
        target, _, label = body.partition(" ")
        if label.strip():
            return label.strip()
        return target.lstrip("#").replace("#", ".")
    return body  # {@code x}, {@literal x}, {@value X}, unknown tags: keep the text


def strip_markup(text: str) -> str:
    """Replace Javadoc/TSDoc inline tags with their text, and remove HTML."""
    text = _INLINE_TAG.sub(_render_inline_tag, text)
    text = _HTML_TAG.sub("", text)
    return html.unescape(text)


def first_sentence(text: str) -> str:
    """Return the first sentence of ``text``.

    ``text`` is already clean: one line, single spaces, no markup.

    The spec's rule: the summary is the text up to and including the first
    period that is followed by whitespace, or the whole text if there is none.
    "v1.2" and "java.util.List" survive because their periods are not followed
    by whitespace. A period that ends one of ``ABBREVIATIONS`` is skipped.

    Examples:
        "Formats a range. Second sentence."    -> "Formats a range."
        "Formats a range"                      -> "Formats a range"
        "Parses v1.2 strings. More."           -> "Parses v1.2 strings."
        "Parses dates, e.g. 2026-12-10. More." -> "Parses dates, e.g. 2026-12-10."
    """
    for match in _SENTENCE_END.finditer(text):
        if _ENDS_IN_ABBREVIATION.search(text, 0, match.start()):
            continue
        return text[: match.start() + 1]
    return text


_PARAM_TAG = re.compile(r"^@param\s+(\S+)\s*(.*)$")


def param_descriptions(raw_comment: str | None) -> dict[str, str]:
    """Map each ``@param`` name to the first sentence of its description.

    Used for Java record components, whose only documentation is the record's
    own ``@param`` tags. A description may continue on following lines until
    the next block tag.
    """
    if not raw_comment:
        return {}
    found: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in clean_doc_comment(raw_comment).splitlines():
        match = _PARAM_TAG.match(line.strip())
        if match:
            current = found.setdefault(match.group(1), [])
            current.append(match.group(2))
        elif _BLOCK_TAG_LINE.match(line):
            current = None
        elif current is not None:
            current.append(line)
    result = {}
    for name, parts in found.items():
        text = _WHITESPACE.sub(" ", strip_markup(" ".join(parts))).strip()
        if text:
            result[name] = first_sentence(text)
    return result


def summarize(raw_comment: str | None) -> str | None:
    """Full pipeline. Returns None when there is no usable description."""
    if not raw_comment:
        return None
    text = cut_block_tags(clean_doc_comment(raw_comment))
    text = _WHITESPACE.sub(" ", strip_markup(text)).strip()
    if not text:
        return None
    return first_sentence(text)
