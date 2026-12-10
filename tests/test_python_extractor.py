from pathlib import Path

import pytest

from apropo.extract import extract_file, extract_source, grammar_for
from apropo.extract.python import summarize_docstring
from golden import assert_golden, extract_tree

FIXTURES = Path(__file__).parent / "fixtures" / "python"


def by_name(entries):
    return {e.name: e for e in entries}


def test_golden_fixture_tree():
    assert_golden(extract_tree("python", FIXTURES / "src"), FIXTURES / "expected.json")


@pytest.fixture(scope="module")
def cart():
    path = FIXTURES / "src" / "shop" / "cart.py"
    return by_name(extract_file("python", path, "src/shop/cart.py"))


def test_public_classes_functions_and_nested_classes(cart):
    assert set(cart) == {"LineItem", "Cart", "Cart.Discount", "Status", "PriceSource", "total_of"}


def test_kinds_and_base_classes(cart):
    assert cart["Status"].kind == "enum" and cart["Status"].signature == "Status(enum.Enum)"
    assert cart["PriceSource"].kind == "protocol"
    assert cart["total_of"].kind == "function"
    assert cart["LineItem"].kind == "class" and cart["LineItem"].signature is None


def test_members(cart):
    names = [m.name for m in cart["LineItem"].members]
    # Documented property kept; undocumented getter, setter, _private and __repr__ left out.
    assert names == ["total"]
    cart_members = {m.name: m for m in cart["Cart"].members}
    assert list(cart_members) == ["add", "get", "checkout", "empty", "undocumented"]
    assert cart_members["get"].summary == "Look up a line by SKU or position."  # overloads collapse
    assert cart_members["add"].signature == "add(item: LineItem, *, merge: bool = True) -> None"  # no self
    assert cart_members["empty"].signature == "empty() -> Cart"  # no cls
    assert cart_members["undocumented"].summary is None


def test_summaries(cart):
    assert cart["LineItem"].summary == "One product in a cart, with its quantity and unit price."
    assert cart["Cart"].summary == "A customer's cart; see LineItem and add."
    assert cart["Cart.Discount"].summary == "A percentage off the whole cart, e.g. 10 for ten percent."
    assert {m.name: m.summary for m in cart["Cart"].members}["add"] == \
        "Add `item`, merging it into an existing line for the same SKU."
    assert cart["total_of"].summary == "Sum the line totals."
    assert cart["total_of"].signature == "total_of(items: list[LineItem], /, *extra: int, **options) -> int"


def test_line_points_at_def_not_decorator(cart):
    assert cart["LineItem"].line == 11  # @dataclass is line 10


def test_dunder_all_decides_what_is_public():
    path = FIXTURES / "src" / "shop" / "internal" / "api.py"
    names = set(by_name(extract_file("python", path, "src/shop/internal/api.py")))
    assert names == {"exported", "Visible"}


@pytest.mark.parametrize("doc, expected", [
    ("Return the foo", "Return the foo"),  # PEP 257 summary line without a period
    ("Return the foo.\n\nMore detail.", "Return the foo."),
    ("\n    Indented first line.\n    Second line of the same paragraph.\n    ", "Indented first line."),
    ("Spans two\n    lines of one paragraph\n\n    Next.", "Spans two lines of one paragraph"),
    ("Uses :func:`pkg.mod.run` and :ref:`the guide <guide>`.", "Uses pkg.mod.run and the guide."),
    ("", None),
])
def test_summarize_docstring(doc, expected):
    assert summarize_docstring(doc) == expected


def test_module_is_the_directory_and_stubs_are_skipped():
    [entry] = extract_source("python", "python", b'def f():\n    """Hi."""\n', "pkg/sub/m.py")
    assert entry.module == "pkg/sub"
    assert grammar_for("python", "pkg/m.pyi") is None and grammar_for("python", "pkg/m.py") == "python"
