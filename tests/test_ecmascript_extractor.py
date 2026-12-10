from pathlib import Path

import pytest

from codemap.extract import extract_file, extract_source, grammar_for
from golden import assert_golden, extract_tree

FIXTURES = Path(__file__).parent / "fixtures"
TS = FIXTURES / "typescript"
JS = FIXTURES / "javascript"


def entries(language, root):
    found = {}
    for path in sorted((root / "src").rglob("*")):
        if path.is_file():
            for e in extract_file(language, path, path.relative_to(root / "src").as_posix()):
                found[e.name] = e
    return found


@pytest.fixture(scope="module")
def ts():
    return entries("typescript", TS)


@pytest.fixture(scope="module")
def js():
    return entries("javascript", JS)


def members(entry):
    return {m.name: m for m in entry.members}


def test_golden_typescript():
    assert_golden(extract_tree("typescript", TS / "src"), TS / "expected.json")


def test_golden_javascript():
    assert_golden(extract_tree("javascript", JS / "src"), JS / "expected.json")


# --- TypeScript ---


def test_only_exported_declarations(ts):
    assert set(ts) == {
        "BoardService", "ColumnStrategy", "Board", "CardId", "Result", "Priority", "laterExported",
        "CardListProps", "CardList", "Badge", "CardListPage",
        "formatRelative", "toSlug", "parse", "pad", "stream", "cardApi",
    }  # not: Hidden, helper, MAX_DAYS, Something (re-export)


def test_doc_comment_precedes_export_statement_even_with_decorator(ts):
    assert ts["BoardService"].summary == "Moves cards between columns, e.g. on drag and drop."


def test_class_member_visibility_and_trimming(ts):
    assert list(members(ts["BoardService"])) == ["constructor", "moveCard", "onMoved", "name", "create", "reset"]
    # not: audit (private), #secret, _internal, `get count` (undocumented accessor)


def test_signatures(ts):
    m = members(ts["BoardService"])
    assert m["constructor"].signature == "constructor(api: Api)"  # `private readonly` stripped
    assert m["name"].signature == "get name(): string"
    assert m["create"].signature == "create<T extends Card>(seed: T, ...rest: T[]): BoardService"
    assert ts["Result"].signature == "Result<T, E = Error>"
    assert ts["formatRelative"].signature == "formatRelative(d: Date, now?: Date): string"


def test_overloads_collapse(ts):
    assert ts["pad"].signature == "pad(n: number): string"
    assert ts["pad"].summary == "Overloaded: one entry."


def test_wrapped_and_arrow_function_consts(ts):
    assert ts["Badge"].kind == "function" and ts["Badge"].summary == "A memoized badge."
    assert ts["toSlug"].signature == "toSlug(s: string): string"


def test_export_clause_exports_earlier_declaration(ts):
    assert ts["laterExported"].summary == "Exported later through an export clause."


def test_declaration_files_are_skipped():
    assert grammar_for("typescript", "types/global.d.ts") is None
    assert grammar_for("typescript", "a/b.tsx") == "tsx"


# --- JavaScript ---


def test_javascript_entries(js):
    assert set(js) == {"LruCache", "memoize", "double", "debounce", "anon", "Button"}
    # not: hiddenHelper (@internal), legacy (CommonJS is not supported yet)


def test_jsdoc_private_and_js_private_names(js):
    assert list(members(js["LruCache"])) == ["constructor", "get", "set", "from"]
    # not: rebalance (@private), #evict, _debug, `get size` (undocumented accessor)


def test_javascript_signatures(js):
    assert js["double"].signature == "double(x)"
    assert members(js["LruCache"])["from"].signature == "from(entries, limit = 100)"
    assert js["anon"].signature == "anon(input)"


def test_jsx_component(js):
    assert js["Button"].module == "ui" and js["Button"].summary == "A clickable button."


def test_root_level_file_module():
    (entry,) = extract_source("javascript", "javascript", b"/** Hi. */ export function f() {}", "index.js")
    assert entry.module == "(root)"


def test_exported_object_with_functions_is_an_api_object(ts):
    api = ts["cardApi"]
    assert api.kind == "object" and api.summary == "REST client for cards."
    assert [m.name for m in api.members] == ["get", "getAll", "update", "delete"]  # not _raw, not baseUrl
    m = members(api)
    assert m["get"].signature == "get(id: number): Promise<Card>"
    assert m["getAll"].summary.startswith("Lists every card")  # getter-like names are not trimmed here
    assert "LEVELS" not in ts  # data-only objects are not cataloged
