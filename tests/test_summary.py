import pytest

from apropo.summary import (
    clean_doc_comment,
    cut_block_tags,
    first_sentence,
    strip_markup,
    summarize,
)


def test_clean_strips_delimiters_and_gutter():
    raw = "/**\n * Formats a range.\n *   Indented.\n */"
    assert clean_doc_comment(raw) == "Formats a range.\nIndented."


def test_clean_single_line():
    assert clean_doc_comment("/** Moves a card. */") == "Moves a card."


def test_cut_block_tags_stops_at_first_tag():
    text = "Formats a date.\nMore detail.\n@param d the date\n@return text"
    assert cut_block_tags(text) == "Formats a date.\nMore detail."


def test_cut_block_tags_when_comment_is_only_tags():
    assert cut_block_tags("@deprecated use Bar") == ""


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Uses {@link java.time.Month}.", "Uses java.time.Month."),
        ("See {@link Foo#bar(int)}.", "See Foo.bar(int)."),
        ("See {@link #bar()}.", "See bar()."),
        ("See {@link Foo#bar the bar method}.", "See the bar method."),
        ("Returns {@code null} if absent.", "Returns null if absent."),
        ("A <b>bold</b> claim &amp; more.", "A bold claim & more."),
        ("Compares a &lt; b.", "Compares a < b."),
    ],
)
def test_strip_markup(text, expected):
    assert strip_markup(text) == expected


# --- first_sentence: these define the rule. They fail until it is implemented. ---


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Formats a range. Second sentence.", "Formats a range."),
        ("Formats a range", "Formats a range"),
        ("Formats a range.", "Formats a range."),
        ("Parses v1.2 strings. More.", "Parses v1.2 strings."),
        ("Wraps java.util.List safely. More.", "Wraps java.util.List safely."),
        # Abbreviations in ABBREVIATIONS don't end the sentence (decision 2026-12-10).
        ("Parses dates, e.g. 2026-12-10. More.", "Parses dates, e.g. 2026-12-10."),
        ("Returns the key, i.e. the id. More.", "Returns the key, i.e. the id."),
        ("Compares a vs. b. More.", "Compares a vs. b."),
        ("Lists tags (e.g. bug). More.", "Lists tags (e.g. bug)."),
        ("Accepts E.G. caps. More.", "Accepts E.G. caps."),
        # Whole words only: "pvs" is not "vs".
        ("Reads pvs. More.", "Reads pvs."),
        # Known trade-off: an "etc." that really ends a sentence runs on into
        # the next one. Accepted; summaries ending in "etc." are rare.
        ("Supports A, B, etc. Second.", "Supports A, B, etc. Second."),
    ],
)
def test_first_sentence(text, expected):
    assert first_sentence(text) == expected


def test_summarize_full_pipeline():
    raw = """/**
     * Formats a start/end pair as a {@link Range}. More detail here.
     * @param start the start
     */"""
    assert summarize(raw) == "Formats a start/end pair as a Range."


@pytest.mark.parametrize("raw", [None, "", "/** */", "/**\n * @return nothing\n */"])
def test_summarize_returns_none_without_description(raw):
    assert summarize(raw) is None


# Found by an M1 spot-check on toodoo (PR #5) and confirmed missing on main, 2026-12-10.
@pytest.mark.parametrize("raw, expected", [
    ("/** Updates the rule at {@code PUT /cards/{cardId}/recurrence} for a card. */",
     "Updates the rule at PUT /cards/{cardId}/recurrence for a card."),
    ("/** Returns a `List<Card>` of the archived cards. */", "Returns a `List<Card>` of the archived cards."),
    ("/** Returns a {@code Map<String, List<Long>>} keyed by board. */", "Returns a Map<String, List<Long>> keyed by board."),
    ("/** Returns a List<Card> sorted by <b>due date</b> &amp; priority. */",
     "Returns a List<Card> sorted by due date & priority."),
    ("/** Wraps a <p>paragraph</p> and a <a href=\"x\">link</a>. */", "Wraps a paragraph and a link."),
    ("/** Shows `a &lt; b` literally. */", "Shows `a &lt; b` literally."),
    ("/** Unclosed {@code tag here. */", "Unclosed {@code tag here."),
    ("/** The title, or {@value #HIDDEN_TITLE} if hidden. */", "The title, or HIDDEN_TITLE if hidden."),
    ("/** Up to {@value Limits#MAX} items. */", "Up to Limits.MAX items."),
])
def test_generics_braces_and_code_survive_markup_stripping(raw, expected):
    assert summarize(raw) == expected


def test_long_summary_is_capped_at_a_word():
    from apropo.summary import MAX_SUMMARY
    s = summarize("/** " + "word " * 100 + "end. */")
    assert len(s) <= MAX_SUMMARY and s.endswith("word…")
    assert summarize("/** Short. */") == "Short."
