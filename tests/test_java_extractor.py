from pathlib import Path

import pytest

from codemap.extract import extract_file, extract_source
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
        "Color", "Marker", "Point", "Shape", "Shape.Unit", "Shapes", "Shapes.Builder", "Undocumented",
    }


def test_non_public_members_are_excluded(fixture_entries):
    names = [m.name for m in fixture_entries["Shapes"].members]
    assert names == ["Shapes", "scaleAll", "join", "count"]  # no helper/internal/hidden
    assert [m.name for m in fixture_entries["Shape"].members] == ["area", "describe"]  # no secret


def test_javadoc_found_through_annotations(fixture_entries):
    scale = by_name(fixture_entries["Shapes"].members)["scaleAll"]
    assert scale.summary == "Scales every shape by a factor, e.g. 2.0 doubles them."
    assert fixture_entries["Shapes"].summary == "Factory and helpers for Shape instances."


def test_line_comment_is_not_a_doc_comment(fixture_entries):
    assert by_name(fixture_entries["Shapes"].members)["count"].summary is None


def test_record_accessors_use_param_tags(fixture_entries):
    members = by_name(fixture_entries["Point"].members)
    assert members["x"].signature == "x(): double"
    assert members["x"].summary == "horizontal"


def test_default_package_and_plain_block_comment():
    (entry,) = extract("/* not javadoc */\npublic class A { /**/ public void f() {} }")
    assert entry.module == "(default package)"
    assert entry.summary is None
    assert entry.members[0].summary is None  # "/**/" is an empty comment, not Javadoc


def test_signature_shapes():
    (entry,) = extract(
        "public class A {\n"
        "  public static <K, V> java.util.Map<K, V> of(K k, V[] v, int legacy[], Object... rest) { return null; }\n"
        "  public A(final @Ann String s) {}\n"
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
