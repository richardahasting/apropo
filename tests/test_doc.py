import pytest

from codemap.extract.doc import collapse, first_sentence, summarize


@pytest.mark.parametrize(
    "comment, expected",
    [
        ("/** Does a thing. More detail. */", "Does a thing."),
        ("/**\n * Multi-line\n * summary here. Second.\n */", "Multi-line summary here."),
        ("/** No period at all */", "No period at all"),
        ("/** Uses e.g. a cache. Then more. */", "Uses e.g. a cache."),
        ("/** Version 2.5 is supported. */", "Version 2.5 is supported."),
        ("/**\n * @param x only tags\n */", None),
        ("/** Text.\n * @return y */", "Text."),
        ("/** <p>HTML</p> &amp; entities. */", "HTML & entities."),
        ("/** See {@link Foo#bar the bar}. */", "See the bar."),
        ("/** See {@link Foo#bar}. */", "See Foo.bar."),
        ("/** Body of {@code PUT /cards/{id}/x} (#1). Rest. */", "Body of PUT /cards/{id}/x (#1)."),
        ("/** Or {@value #HIDDEN}. */", "Or HIDDEN."),
        ("/** Keeps `<theme>` in code. */", "Keeps `<theme>` in code."),
        ("/** */", None),
    ],
)
def test_summarize(comment, expected):
    assert summarize(comment) == expected


def test_long_summary_is_capped():
    text = "/** " + "word " * 100 + "end. */"
    out = summarize(text)
    assert len(out) <= 200 and out.endswith("…")


def test_first_sentence_empty():
    assert first_sentence("   ") is None


def test_collapse():
    assert collapse("( int  a ,\n  int ... b )") == "(int a, int... b)"
