import re
import shutil
from pathlib import Path

import pytest

from codemap.cli import main
from codemap.search import query_words, search, stem, words
from codemap.stats import format_stats


def t(name, summary=None, kind="class", module="app", members=(), path=None, line=1):
    return {
        "name": name, "kind": kind, "path": path or f"{module}/{name}.java", "line": line,
        "module": module, "summary": summary, "signature": None,
        "members": [{"name": n, "signature": f"{n}()", "line": 10 + i, "summary": s}
                    for i, (n, s) in enumerate(members)],
    }


@pytest.mark.parametrize("text, expected", [
    ("DateRangeFormatter", ["date", "range", "formatter"]),
    ("parseISODate", ["parse", "iso", "date"]),
    ("snake_case_name", ["snake", "case", "name"]),
    ("HTTPServer2", ["http", "server", "2"]),
])
def test_words_splits_identifiers(text, expected):
    assert words(text) == expected


def test_stem_conflates_inflections_but_not_compounds():
    assert stem("parse") == stem("parser") == stem("parsing") == stem("parsed")
    assert stem("format") == stem("formatter") == stem("formatting") == stem("formats")
    assert stem("check") == stem("checking")
    assert stem("check") != stem("checklist")


def test_query_drops_stopwords_unless_nothing_is_left():
    assert query_words(["format", "a", "date"]) == ["format", "date"]
    assert query_words(["to", "be"]) == ["to", "be"]


def test_name_match_beats_summary_match():
    types = [
        t("Helper", "Formats a date for display."),
        t("DateFormatter", "Turns things into text."),
    ]
    assert [h.title for h in search(types, ["date", "formatter"])][0] == "DateFormatter"


def test_matching_every_word_beats_matching_one_strongly():
    types = [t("Permission"), t("PermissionChecker")] + [t(f"Checker{i}") for i in range(5)]
    hits = search(types, ["permission", "checker"])
    assert hits[0].title == "PermissionChecker"


def test_rare_word_outweighs_common_word():
    # "card" is everywhere, "archive" is rare: the archive thing should rank first.
    types = [t(f"Card{i}") for i in range(20)] + [t("Archiver", "Moves old records away.")]
    hits = search(types, ["card", "archive"])
    assert hits[0].title == "Archiver"


def test_stem_match_but_not_compound():
    types = [t("ChecklistService"), t("AccessChecking")]
    titles = [h.title for h in search(types, ["check"])]
    assert titles[0] == "AccessChecking"


def test_short_words_do_not_prefix_match():
    assert search([t("Identity")], ["id"]) == []


def test_members_are_found_and_capped_per_type():
    big = t("CardService", "Card lifecycle.", members=[(f"archiveCard{i}", None) for i in range(10)])
    hits = search([big], ["archive"], limit=10)
    assert len(hits) == 3  # MAX_PER_TYPE; the type itself does not mention archiving
    assert all(h.kind == "member" for h in hits)
    assert hits[0].title.startswith("CardService.archiveCard")


def test_whole_name_bonus_puts_exact_name_first():
    types = [t("Card", "A card."), t("CardRenderer", "Draws a card.")]
    assert search(types, ["card"])[0].title == "Card"


def test_no_match_and_empty_query():
    assert search([t("Foo")], ["zebra"]) == []
    assert search([t("Foo")], ["---"]) == []


def test_stats_reports_coverage_and_worst_modules():
    catalog = {
        "project": "demo", "generated": "now", "module_files": {"ui": "ui.md"},
        "types": [t("A", "Has one.", module="core"), t("B", module="ui"), t("C", module="ui", path="ui/C.ts")],
    }
    out = format_stats(catalog, 0.9)
    assert re.search(r"types:\s+3\s+33% summarized \(below the 90% target\)", out)
    assert re.search(r"java\s+2 types\s+50%", out)
    assert re.search(r"typescript\s+1 type\s+0%", out)
    assert re.search(r"ui\s+2 of 2\s+\(0% done\)\s+ui\.md", out)
    assert "core" not in out.split("most first:")[1]


# --- CLI, against the Java fixture repo -------------------------------------

FIXTURES = Path(__file__).parent / "fixtures" / "java" / "src"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    shutil.copytree(FIXTURES, tmp_path / "src")
    (tmp_path / ".codemap.toml").write_text(
        '[project]\nname = "demo"\n\n[[source]]\npath = "src"\nlanguage = "java"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_cli_search_builds_the_map_first(repo, capsys):
    assert not (repo / ".codemap").exists()
    assert main(["search", "shape", "area"]) == 0
    out = capsys.readouterr().out
    assert "src/com/example/shapes/" in out
    assert (repo / ".codemap" / "codemap.json").exists()


def test_cli_search_sees_a_file_added_after_the_first_build(repo, capsys):
    main(["build"])
    capsys.readouterr()
    (repo / "src/com/example/shapes/Hexagon.java").write_text(
        "package com.example.shapes;\n\n/** A six-sided tile for the board. */\npublic class Hexagon {}\n"
    )
    assert main(["search", "hexagon"]) == 0
    assert "Hexagon — src/com/example/shapes/Hexagon.java:4" in capsys.readouterr().out


def test_cli_search_no_match(repo, capsys):
    assert main(["search", "zebra"]) == 0
    assert "nothing matches" in capsys.readouterr().out


def test_cli_stats(repo, capsys):
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("codemap: demo")
    assert "summarized" in out


def test_cli_search_without_config_exits_2(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["search", "x"]) == 2
