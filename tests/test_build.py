"""End-to-end build tests against the sample project, including golden output."""

import json
import os
import shutil
from pathlib import Path

from conftest import GOLDEN, STAMP

from codemap.build import build
from codemap.config import load
from codemap.search import load_symbols


def output_files(root: Path) -> dict[str, str]:
    out = root / ".codemap"
    files = {"INDEX.md": (out / "INDEX.md").read_text()}
    for f in sorted((out / "modules").glob("*.md")):
        files[f"modules/{f.name}"] = f.read_text()
    files["codemap.json"] = (out / "codemap.json").read_text()
    return files


def test_golden_output(sample):
    build(load(sample), timestamp=STAMP)
    actual = output_files(sample)
    golden = GOLDEN / "sample"
    if os.environ.get("UPDATE_GOLDEN"):
        shutil.rmtree(golden, ignore_errors=True)
        for name, text in actual.items():
            (golden / name).parent.mkdir(parents=True, exist_ok=True)
            (golden / name).write_text(text)
    expected = {
        str(p.relative_to(golden)): p.read_text() for p in sorted(golden.rglob("*")) if p.is_file()
    }
    assert actual == expected


def names(root):
    return {s.name for s in load_symbols(root / ".codemap")}


def test_visibility_rules(sample):
    build(load(sample), timestamp=STAMP)
    found = names(sample)
    # Public Java types, nested public types, interface members.
    assert {"DateRangeFormatter", "DateRangeFormatter.Range", "Shape", "Shape.Color"} <= found
    # Package-private and private types are not listed.
    assert not {"Internal", "DateRangeFormatter.Hidden"} & found
    # TypeScript: only exports, never test files or test folders.
    assert {"toLocalDateStr", "formatDateTime", "ApiClient", "Button", "Fallback"} <= found
    assert not {"notExported", "shouldNotAppear", "alsoHidden"} & found


def test_member_filtering(sample):
    build(load(sample), timestamp=STAMP)
    by_name = {s.name: s for s in load_symbols(sample / ".codemap")}
    java_members = {m.name for m in by_name["DateRangeFormatter"].members}
    assert java_members == {"format", "formatRelative", "getSplitToken", "undocumented"}
    ts_members = {m.name for m in by_name["ApiClient"].members}
    assert ts_members == {"get", "post"}


def test_include_private(sample):
    cfg_path = sample / ".codemap.toml"
    cfg_path.write_text(cfg_path.read_text() + "\n[extract]\ninclude_private = true\n")
    build(load(sample), timestamp=STAMP)
    found = names(sample)
    assert {"Internal", "DateRangeFormatter.Hidden", "notExported"} <= found


def test_incremental_build(sample):
    cfg = load(sample)
    first = build(cfg, timestamp=STAMP)
    assert first.parsed == first.files == 7
    second = build(cfg, timestamp=STAMP)
    assert second.parsed == 0
    # Touching without changing content is a cache hit (hash matches).
    f = sample / "web/src/utils/date.ts"
    f.touch()
    os.utime(f, ns=(1, 1))
    assert build(cfg, timestamp=STAMP).parsed == 0
    # Real edits are re-parsed, and show up in the output.
    f.write_text(f.read_text() + "\n/** Brand new. */\nexport function addedLater() {}\n")
    third = build(cfg, timestamp=STAMP)
    assert third.parsed == 1
    assert "addedLater" in names(sample)


def test_deleted_files_leave_the_map(sample):
    cfg = load(sample)
    build(cfg, timestamp=STAMP)
    (sample / "web/src/api/client.ts").unlink()
    build(cfg, timestamp=STAMP)
    assert "ApiClient" not in names(sample)
    assert not (sample / ".codemap/modules/web-src-api.md").exists()
    cache = json.loads((sample / ".codemap/cache/files.json").read_text())
    assert "typescript:web/src/api/client.ts" not in cache["files"]


def test_missing_source_is_a_warning(sample):
    cfg_path = sample / ".codemap.toml"
    cfg_path.write_text(cfg_path.read_text() + '\n[[source]]\npath = "nope"\nlanguage = "java"\n')
    res = build(load(sample), timestamp=STAMP)
    assert any("nope" in w for w in res.warnings)
    assert res.symbols


def test_index_cap(sample):
    cfg_path = sample / ".codemap.toml"
    cfg_path.write_text(cfg_path.read_text() + "\n[output]\nmax_index_lines = 8\n")
    build(load(sample), timestamp=STAMP)
    index = (sample / ".codemap/INDEX.md").read_text().splitlines()
    assert len(index) <= 8
    assert "more modules not listed" in index[-1]
