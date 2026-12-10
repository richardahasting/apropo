import json
import shutil
from pathlib import Path

import pytest

import codemap.build as build_mod
from codemap.build import build, glob_to_regex
from codemap.cli import main
from codemap.config import load_config
from codemap.render import module_filenames, shorten_signature, split_top_level

JAVA_FIXTURES = Path(__file__).parent / "fixtures" / "java" / "src"

CONFIG = """
[project]
name = "demo"

[[source]]
path = "src"
language = "java"
exclude = ["**/Undocumented.java"]
"""


@pytest.fixture
def repo(tmp_path):
    """A throwaway repo: the Java fixtures under src/, plus a config."""
    shutil.copytree(JAVA_FIXTURES, tmp_path / "src")
    (tmp_path / ".codemap.toml").write_text(CONFIG)
    return tmp_path


def config_for(repo):
    return load_config(repo / ".codemap.toml")


def test_cold_build_writes_outputs(repo):
    result = build(config_for(repo))
    out = repo / ".codemap"
    assert result.wrote and not result.errors
    assert result.files == 5  # Undocumented.java is excluded
    assert result.parsed == 5 and result.reused == 0
    assert (out / ".gitignore").read_text() == "*\n"

    index = (out / "INDEX.md").read_text()
    assert index.startswith("# demo code map (generated ")
    assert "- com.example.shapes (" in index and "→ shapes.md" in index

    module = (out / "shapes.md").read_text()
    assert "### Point(double x, double y) (record) — src/com/example/shapes/Point.java:8" in module
    assert "- getName(): String — A documented getter is kept." in module
    assert "- count(): int\n" in module  # undocumented member: signature only

    data = json.loads((out / "codemap.json").read_text())
    assert data["module_files"] == {"com.example.shapes": "shapes.md"}
    assert len(data["types"]) == result.types


def test_warm_build_parses_nothing_and_writes_nothing(repo):
    build(config_for(repo))
    index_mtime = (repo / ".codemap" / "INDEX.md").stat().st_mtime_ns
    result = build(config_for(repo))
    assert result.parsed == 0 and result.reused == 5
    assert not result.wrote
    assert (repo / ".codemap" / "INDEX.md").stat().st_mtime_ns == index_mtime


def test_touched_but_unchanged_file_is_not_reparsed(repo):
    build(config_for(repo))
    color = repo / "src/com/example/shapes/Color.java"
    color.write_bytes(color.read_bytes())  # new mtime, same content
    result = build(config_for(repo))
    assert result.parsed == 0 and not result.wrote


def test_edited_file_is_reparsed(repo):
    build(config_for(repo))
    color = repo / "src/com/example/shapes/Color.java"
    color.write_text(color.read_text().replace("Primary display colors.", "Display colors."))
    result = build(config_for(repo))
    assert result.parsed == 1 and result.wrote
    assert "Display colors." in (repo / ".codemap" / "shapes.md").read_text()


def test_deleted_file_disappears_and_stale_module_file_is_removed(repo):
    other = repo / "src/org/other"
    other.mkdir(parents=True)
    (other / "Thing.java").write_text("package org.other;\n/** A thing. */\npublic class Thing {}\n")
    build(config_for(repo))
    out = repo / ".codemap"
    names = json.loads((out / "codemap.json").read_text())["module_files"]
    thing_file = names["org.other"]
    assert (out / thing_file).exists()

    shutil.rmtree(other)
    result = build(config_for(repo))
    assert result.wrote
    assert not (out / thing_file).exists()
    assert "org.other" not in (out / "INDEX.md").read_text()


def test_renderer_change_rewrites_outputs_without_parsing(repo, monkeypatch):
    build(config_for(repo))
    monkeypatch.setattr(build_mod, "render_fingerprint", lambda: "a different renderer")
    result = build(config_for(repo))
    assert result.wrote and result.parsed == 0
    assert not build(config_for(repo)).wrote  # and only once


def test_extractor_change_reparses_everything(repo, monkeypatch):
    build(config_for(repo))
    monkeypatch.setattr(build_mod, "extract_fingerprint", lambda: "a different extractor")
    assert build(config_for(repo)).parsed == 5


def test_corrupt_cache_means_cold_build_not_failure(repo):
    build(config_for(repo))
    (repo / ".codemap" / "cache" / "files.json").write_text("{not json")
    result = build(config_for(repo))
    assert result.parsed == 5 and not result.errors


def test_parallel_path_gives_same_output(repo, monkeypatch):
    serial = build(config_for(repo), force=True)
    expected = json.loads((repo / ".codemap" / "codemap.json").read_text())["types"]
    monkeypatch.setattr(build_mod, "PARALLEL_THRESHOLD", 1)  # force the process pool
    parallel = build(config_for(repo), force=True)
    assert parallel.parsed == serial.parsed == 5
    assert json.loads((repo / ".codemap" / "codemap.json").read_text())["types"] == expected


def test_symlinked_source_dir(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "src").symlink_to(JAVA_FIXTURES)
    (tmp_path / "repo" / ".codemap.toml").write_text(CONFIG)
    result = build(config_for(tmp_path / "repo"))
    assert result.files == 5 and not result.errors
    assert "src/com/example/shapes/Point.java" in (tmp_path / "repo" / ".codemap" / "shapes.md").read_text()


def test_missing_source_dir_is_a_config_error(repo):
    shutil.rmtree(repo / "src")
    with pytest.raises(Exception, match="not a directory"):
        build(config_for(repo))


@pytest.mark.parametrize(
    "pattern, path, matches",
    [
        ("**/*.test.ts", "a.test.ts", True),
        ("**/*.test.ts", "x/y/a.test.ts", True),
        ("**/*.test.ts", "a.ts", False),
        ("**/__generated__/**", "x/__generated__/a.ts", True),
        ("*.java", "x/A.java", False),  # * stays within one directory
        ("gen/*.java", "gen/A.java", True),
    ],
)
def test_glob_to_regex(pattern, path, matches):
    assert bool(glob_to_regex(pattern).match(path)) is matches


def test_module_filenames():
    assert module_filenames(["com.toodoo.board", "com.toodoo.util.dates"]) == {
        "com.toodoo.board": "board.md",
        "com.toodoo.util.dates": "util-dates.md",
    }
    assert module_filenames(["com.toodoo", "com.toodoo.board"]) == {
        "com.toodoo": "toodoo.md",
        "com.toodoo.board": "board.md",
    }
    assert module_filenames(["com.example.shapes"]) == {"com.example.shapes": "shapes.md"}
    # Java packages and web directories in one repo are shortened separately.
    assert module_filenames(
        ["com.toodoo.board", "com.toodoo.service", "toodoo-web/src", "toodoo-web/src/api", "toodoo-mcp/src"]
    ) == {
        "com.toodoo.board": "board.md",
        "com.toodoo.service": "service.md",
        "toodoo-mcp/src": "toodoo-mcp.md",
        "toodoo-web/src": "toodoo-web.md",
        "toodoo-web/src/api": "api.md",
    }


def test_cli_quiet_without_config_is_silent_success(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["build", "--quiet"]) == 0
    assert capsys.readouterr().out == ""


def test_cli_quiet_with_bad_config_still_exits_zero(repo, monkeypatch, capsys):
    shutil.rmtree(repo / "src")
    monkeypatch.chdir(repo)
    assert main(["build", "--quiet"]) == 0
    assert capsys.readouterr().out.startswith("codemap: map not updated:")


def test_cli_build_prints_hook_line(repo, monkeypatch, capsys):
    monkeypatch.chdir(repo)
    assert main(["build", "--quiet"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("codemap: ") and "types indexed" in out and ".codemap/INDEX.md" in out


def test_split_top_level_ignores_nested_commas():
    assert split_top_level("Map<String, List<Integer>> m, int[] a, Pair<A, B> p") == [
        "Map<String, List<Integer>> m", "int[] a", "Pair<A, B> p",
    ]


def test_shorten_signature():
    assert shorten_signature("P(int a, int b)") == "P(int a, int b)"
    assert shorten_signature("P(int a, Map<K, V> b, int c, int d, int e, int f)") == (
        "P(int a, Map<K, V> b, int c, int d, … 2 more)"
    )
    assert shorten_signature("Box<T>") == "Box<T>"


# --- Safety: a cloned repo's config or contents must not make codemap write elsewhere. ---


def test_symlinked_output_dir_is_refused(repo, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (repo / ".codemap").symlink_to(elsewhere)
    with pytest.raises(Exception, match="symlink"):
        build(config_for(repo))
    assert list(elsewhere.iterdir()) == []


def test_symlinked_cache_dir_is_refused(repo, tmp_path_factory):
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (repo / ".codemap").mkdir()
    (repo / ".codemap" / "cache").symlink_to(elsewhere)
    with pytest.raises(Exception, match="symlink"):
        build(config_for(repo))
    assert list(elsewhere.iterdir()) == []


def test_planted_temp_file_symlink_is_not_followed(repo, tmp_path_factory):
    victim = tmp_path_factory.mktemp("victim") / "precious.txt"
    victim.write_text("keep me")
    (repo / ".codemap").mkdir()
    for name in ("INDEX.md.tmp", ".INDEX.md.tmp", "INDEX.md"):
        (repo / ".codemap" / name).symlink_to(victim)
    build(config_for(repo))
    assert victim.read_text() == "keep me"
    assert not (repo / ".codemap" / "INDEX.md").is_symlink()  # replaced, not followed
