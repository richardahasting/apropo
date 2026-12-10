import json

from conftest import STAMP

from codemap.build import build
from codemap.cli import main
from codemap.config import load
from codemap.search import load_symbols, search, stem


import pytest


@pytest.mark.parametrize(
    "words",
    [
        ("format", "formats", "formatter", "formatting", "formatted"),
        ("date", "dates", "dated"),
        ("entry", "entries"),
        ("box", "boxes"),
        ("class", "classes"),
        ("sort", "sorting", "sorted", "sorter"),
    ],
)
def test_stem_groups_word_forms(words):
    assert len({stem(w) for w in words}) == 1, {w: stem(w) for w in words}


def test_search_ranks_name_matches_first(sample):
    build(load(sample), timestamp=STAMP)
    hits = search(load_symbols(sample / ".codemap"), "date range")
    titles = [h.title for h in hits]
    assert titles[0] in ("class DateRangeFormatter", "record DateRangeFormatter.Range", "interface DateRange")
    assert any("toLocalDateStr" in t for t in titles)


def test_search_finds_members(sample):
    build(load(sample), timestamp=STAMP)
    hits = search(load_symbols(sample / ".codemap"), "area")
    assert hits[0].title.startswith("Shape.area")
    assert hits[0].location.endswith("Shape.java:6")


def test_cli_build_search_stats(sample, capsys, monkeypatch):
    monkeypatch.chdir(sample / "web")  # root is found by walking up
    assert main(["build"]) == 0
    assert "symbols" in capsys.readouterr().out
    assert main(["build", "--quiet"]) == 0
    assert capsys.readouterr().out == ""
    assert main(["search", "button"]) == 0
    assert "Button" in capsys.readouterr().out
    assert main(["search", "--json", "button"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["title"]
    assert main(["search", "zzzqqq"]) == 1
    capsys.readouterr()
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "Symbols: 15" in out and "Least summarized" in out


def test_cli_without_config(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["build"]) == 2
    assert "no .codemap.toml" in capsys.readouterr().err
