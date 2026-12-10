from pathlib import Path

import pytest

from apropo.extract import extract_file, extract_source
from golden import assert_golden, extract_tree

FIXTURES = Path(__file__).parent / "fixtures" / "java"


def extract(code: str):
    return extract_source("java", "java", code.encode(), "T.java")


def by_name(entries):
    return {e.name: e for e in entries}


def test_golden_fixture_tree():
    assert_golden(extract_tree("java", FIXTURES / "src"), FIXTURES / "expected.json")


# --- Targeted checks: these hold even if the golden file is regenerated. ---


@pytest.fixture(scope="module")
def fixture_entries():
    files = sorted((FIXTURES / "src").rglob("*.java"))
    return by_name(e for p in files for e in extract_file("java", p, p.name))


def test_only_public_types_are_cataloged(fixture_entries):
    assert set(fixture_entries) == {
        "Color", "Marker", "Point", "Shape", "Shape.Box", "Shape.Unit", "Shapes", "Shapes.Builder",
        "Undocumented",
    }


def test_private_and_package_private_members_are_excluded(fixture_entries):
    names = [m.name for m in fixture_entries["Shapes"].members]
    assert "internal" not in names and "hidden" not in names
    assert [m.name for m in fixture_entries["Shape"].members] == ["area", "describe"]  # no secret


def test_protected_members_are_included(fixture_entries):
    helper = by_name(fixture_entries["Shapes"].members)["helper"]
    assert helper.summary == "Protected helper for subclasses: included."


def test_undocumented_boilerplate_is_trimmed(fixture_entries):
    names = [m.name for m in fixture_entries["Shapes"].members]
    # Kept: the documented constructor and getter, and getAt (a getter takes no arguments).
    assert names == ["Shapes", "getName", "getAt", "scaleAll", "join", "count", "helper"]
    constructors = [m for m in fixture_entries["Shapes"].members if m.name == "Shapes"]
    assert [c.signature for c in constructors] == ["Shapes()"]  # only the documented one


def test_javadoc_found_through_annotations(fixture_entries):
    scale = by_name(fixture_entries["Shapes"].members)["scaleAll"]
    assert scale.summary == "Scales every shape by a factor, e.g. 2.0 doubles them."
    assert fixture_entries["Shapes"].summary == "Factory and helpers for Shape instances."


def test_line_comment_is_not_a_doc_comment(fixture_entries):
    assert by_name(fixture_entries["Shapes"].members)["count"].summary is None


def test_record_components_go_on_the_type_signature(fixture_entries):
    point = fixture_entries["Point"]
    assert point.signature == "Point(double x, double y)"
    assert [m.name for m in point.members] == ["area"]  # no accessor members


def test_generic_type_signature(fixture_entries):
    assert fixture_entries["Shape.Box"].signature == "Box<T extends Shape>"
    assert fixture_entries["Shapes"].signature is None  # nothing to add to the name


def test_default_package_and_plain_block_comment():
    (entry,) = extract("/* not javadoc */\npublic class A { /**/ public void f() {} }")
    assert entry.module == "(default package)"
    assert entry.summary is None
    assert entry.members[0].summary is None  # "/**/" is an empty comment, not Javadoc


def test_signature_shapes():
    (entry,) = extract(
        "public class A {\n"
        "  public static <K, V> java.util.Map<K, V> of(K k, V[] v, int legacy[], Object... rest) { return null; }\n"
        "  /** Documented, so kept. */ public A(final @Ann String s) {}\n"
        "}"
    )
    sigs = [m.signature for m in entry.members]
    assert sigs == [
        "<K, V> of(K k, V[] v, int[] legacy, Object... rest): java.util.Map<K, V>",
        "A(String s)",
    ]


def test_types_in_method_bodies_are_ignored():
    (entry,) = extract(
        "public class A { public void f() { class Local {} Runnable r = new Runnable() { public void run() {} }; } }"
    )
    assert entry.name == "A"
    assert [m.name for m in entry.members] == ["f"]


def test_undocumented_overrides_are_trimmed_documented_ones_kept():
    from apropo.extract import extract_source

    src = b'''package app;
/** A thing. */
public class Thing implements Runnable {
    @Override public String toString() { return ""; }
    @java.lang.Override public void run() {}
    /** Compares by id only, not by name. */
    @Override public boolean equals(Object o) { return false; }
    @Deprecated public void old() {}
}
'''
    [thing] = extract_source("java", "java", src, "app/Thing.java")
    assert [m.name for m in thing.members] == ["equals", "old"]


def test_javadoc_is_found_past_ordinary_comments():
    """javac attaches the nearest Javadoc across // and /* */ comments (// NOSONAR and friends)."""
    [t] = extract("""package p;
/** A thing. */
// NOSONAR
public class T {
    /** Does it. */
    /* CHECKSTYLE:OFF */
    public void go() {}
    // only a comment
    public void bare() {}
}
""")
    assert t.summary == "A thing."
    assert [(m.name, m.summary) for m in t.members] == [("go", "Does it."), ("bare", None)]
