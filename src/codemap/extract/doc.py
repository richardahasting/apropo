"""Turn a doc comment (Javadoc, TSDoc, JSDoc) into a one-sentence summary."""

from __future__ import annotations

import html
import re

MAX_SUMMARY_CHARS = 200

_INLINE_TAG_START = re.compile(r"\{@(link|linkplain|code|literal|value)\b\s*")
_HTML_TAG = re.compile(r"</?[A-Za-z][^>]*>")
_WS = re.compile(r"\s+")
# Abbreviations whose period does not end a sentence.
_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "vs.", "approx.", "cf.", "Dr.", "Mr.", "Mrs.", "No.")


def is_doc_comment(text: str) -> bool:
    """True for /** ... */ style comments, which both Javadoc and TSDoc use."""
    return text.startswith("/**") and not text.startswith("/**/")


def _inline_tag_text(tag: str, body: str) -> str:
    body = body.strip()
    if tag in ("code", "literal"):
        return body
    # {@link Foo#bar label} -> label; {@link Foo#bar} -> Foo.bar; {@value #X} -> X
    if tag in ("link", "linkplain"):
        target, _, label = body.partition(" ")
        if label.strip() and not target.endswith(","):
            return label.strip()
        body = target
    return body.replace("#", ".").lstrip(".")


def replace_inline_tags(text: str) -> str:
    """Replace {@link ...}, {@code ...} and friends with plain text.

    Braces inside a tag are balanced, so {@code PUT /cards/{id}} keeps its path intact.
    """
    out = []
    pos = 0
    while True:
        m = _INLINE_TAG_START.search(text, pos)
        if not m:
            out.append(text[pos:])
            return "".join(out)
        out.append(text[pos : m.start()])
        depth, i = 1, m.end()
        while i < len(text) and depth:
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
            i += 1
        body = text[m.end() : i - 1] if depth == 0 else text[m.end() :]
        out.append(_inline_tag_text(m.group(1), body))
        pos = i


def _strip_html_outside_code(text: str) -> str:
    """Drop HTML tags and unescape entities, leaving `code spans` untouched."""
    parts = text.split("`")
    for i in range(0, len(parts), 2):  # even indexes are outside backticks
        parts[i] = html.unescape(_HTML_TAG.sub(" ", parts[i]))
    return "`".join(parts)


def comment_body(text: str) -> str:
    """Strip comment delimiters and leading asterisks, keeping line breaks."""
    text = text.strip()
    if text.startswith("/**"):
        text = text[3:]
    elif text.startswith("/*"):
        text = text[2:]
    if text.endswith("*/"):
        text = text[:-2]
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("*"):
            line = line[1:]
            if line.startswith(" "):
                line = line[1:]
        lines.append(line)
    return "\n".join(lines).strip()


def first_sentence(text: str) -> str | None:
    """Return the first sentence of plain text, Javadoc-style.

    A sentence ends at the first period (or ! or ?) followed by whitespace or end
    of text, ignoring common abbreviations such as "e.g.".
    """
    text = text.strip()
    if not text:
        return None
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in ".!?":
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt == "" or nxt.isspace():
                candidate = text[: i + 1]
                if not candidate.endswith(_ABBREVIATIONS):
                    return candidate
        i += 1
    return text


def summarize(comment_text: str) -> str | None:
    """Return the summary sentence of a doc comment, or None if it has none."""
    body = comment_body(comment_text)
    # Everything from the first block tag on is not part of the description.
    kept = []
    for line in body.splitlines():
        if line.lstrip().startswith("@"):
            break
        kept.append(line)
    text = "\n".join(kept)
    text = replace_inline_tags(text)
    text = _strip_html_outside_code(text)
    text = _WS.sub(" ", text).strip()
    sentence = first_sentence(text)
    if not sentence:
        return None
    if len(sentence) > MAX_SUMMARY_CHARS:
        sentence = sentence[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"
    return sentence


def collapse(text: str, limit: int = 160) -> str:
    """Collapse whitespace in a code fragment and cap its length."""
    text = _WS.sub(" ", text).strip()
    text = text.replace("( ", "(").replace(" )", ")").replace(" ,", ",").replace(" ...", "...")
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text
