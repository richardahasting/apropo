"""Turn a raw doc comment into a one-line summary.

Pipeline (``summarize``):
    raw comment text
      -> clean_doc_comment   strip /** */ and leading '*' gutters, keep line breaks
      -> cut_block_tags      drop everything from the first @param/@return/... line
      -> strip_markup        {@link X} -> X, {@code X} -> X, HTML tags and entities
      -> collapse whitespace into single spaces
      -> first_sentence      the one-line summary
      -> cap                 at most MAX_SUMMARY characters, cut at a word
"""

from __future__ import annotations

import html
import re

_BLOCK_TAG_LINE = re.compile(r"^\s*@\w+")
# The start of an inline tag: {@link ...}, {@linkplain ...}, {@code ...}, {@literal ...}, {@value ...}.
# Its end is found by counting braces, so "{@code PUT /cards/{id}}" keeps "/{id}".
_INLINE_TAG_START = re.compile(r"\{@(\w+)")
# Only real HTML tags are markup. "<Card>", "<T>" and "<String, Long>" in a summary are
# generics, and must survive as text.
_HTML_TAG_NAMES = (
    "a abbr b big blockquote br caption cite code dd del dfn div dl dt em font h1 h2 h3 h4 h5 h6 "
    "hr i img ins kbd li ol p pre q s samp small span strike strong sub sup table tbody td tfoot "
    "th thead tr tt u ul var"
).split()
_HTML_TAG = re.compile(r"</?(?:" + "|".join(_HTML_TAG_NAMES) + r")(?:\s[^>]*)?/?>", re.IGNORECASE)
# Literal text: a backtick code span. Shielded from HTML stripping.
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_WHITESPACE = re.compile(r"\s+")
# The longest summary kept. Past this a first sentence is a paragraph, and the map is for scanning.
MAX_SUMMARY = 200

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


def _render_inline_tag(tag: str, body: str) -> str:
    if tag in ("link", "linkplain"):
        # "{@link Foo#bar(int) the bar method}" -> "the bar method"
        # "{@link Foo#bar(int)}"                -> "Foo.bar(int)"
        target, _, label = body.partition(" ")
        if label.strip():
            return label.strip()
        return target.lstrip("#").replace("#", ".")
    if tag == "value":
        return body.lstrip("#").replace("#", ".")  # {@value #MAX} -> MAX, {@value Foo#MAX} -> Foo.MAX
    return body  # {@code x}, {@literal x}, unknown tags: keep the text


def _inline_tags(text: str, literal: list[str]) -> str:
    """Replace each inline tag with its text, matching braces so nested ``{...}`` stay in the body.

    The text of ``{@code}`` and ``{@literal}`` is literal ("{@code List<Card>}" is not HTML):
    it goes into ``literal`` and leaves a placeholder that ``strip_markup`` restores last.
    An unclosed tag is left as it is.
    """
    out = []
    i = 0
    while (m := _INLINE_TAG_START.search(text, i)) is not None:
        depth, j = 1, m.end()
        while j < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[j], 0)
            j += 1
        if depth:
            break
        out.append(text[i:m.start()])
        rendered = _render_inline_tag(m.group(1), text[m.end():j - 1].strip())
        if m.group(1) in ("code", "literal"):
            literal.append(rendered)
            rendered = f"\0{len(literal) - 1}\0"
        out.append(rendered)
        i = j
    out.append(text[i:])
    return "".join(out)


def strip_markup(text: str) -> str:
    """Replace Javadoc/TSDoc inline tags with their text, and remove HTML tags and entities.

    Code is literal: the text of backtick spans, ``{@code}`` and ``{@literal}`` is shielded
    from HTML stripping and entity decoding.
    """
    literal: list[str] = []

    def shield(match: re.Match[str]) -> str:
        literal.append(match.group(0))
        return f"\0{len(literal) - 1}\0"

    text = _CODE_SPAN.sub(shield, text.replace("\0", ""))
    text = _inline_tags(text, literal)
    text = html.unescape(_HTML_TAG.sub("", text))
    return re.sub(r"\0(\d+)\0", lambda m: literal[int(m.group(1))], text)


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


def summarize(raw_comment: str | None) -> str | None:
    """Full pipeline. Returns None when there is no usable description."""
    if not raw_comment:
        return None
    text = cut_block_tags(clean_doc_comment(raw_comment))
    text = _WHITESPACE.sub(" ", strip_markup(text)).strip()
    if not text:
        return None
    return cap(first_sentence(text))


def cap(text: str, limit: int = MAX_SUMMARY) -> str:
    """``text`` cut to at most ``limit`` characters at a word boundary, marked with "…"."""
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    if " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip(" ,;:") + "…"
