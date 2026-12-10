"""The write-time check: the mechanism around the interruption policy."""

import io
import json
from pathlib import Path

import pytest

from apropo import cli
from apropo.config import load_config
from apropo.hook import first_time, new_file_findings, repo_relative
from apropo.search import Hit

CONFIG = """[project]
name = "t"

[[source]]
path = "src"
language = "java"
exclude = ["gen/**"]
"""

EXISTING = '''package p;

/** Archives a card, hiding it from the board until it is restored. */
public class Archiver {
    /** Hides the card. */
    public void archive(long id) {}
}
'''

NEW = '''package p;

/** Hides a card from the board without deleting it. */
public class CardHider {
    /** Hides it. */
    public void hide(long id) {}
}
'''


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "src" / "p").mkdir(parents=True)
    (tmp_path / "src" / "p" / "Archiver.java").write_text(EXISTING)
    (tmp_path / ".apropo.toml").write_text(CONFIG + "\n[write_check]\nenabled = true\n")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    return tmp_path


def hit(path="src/p/Archiver.java", score=0.9, weak=False):
    return Hit(score, "class", "Archiver", path, 4, "Archives a card.", f"{path}:4:Archiver", weak)


def strong(terms):
    return [hit()], 0.7


def findings(repo, rel="src/p/CardHider.java", content=NEW, vector_hits=strong):
    return new_file_findings(load_config(repo / ".apropo.toml"), str(repo / rel), content, vector_hits)


def test_a_new_file_that_resembles_existing_code_is_found(repo):
    [f] = findings(repo)
    assert f.new.name == "CardHider" and [h.title for h in f.matches] == ["Archiver"]


def test_an_existing_file_is_an_overwrite_not_a_new_file(repo):
    assert findings(repo, rel="src/p/Archiver.java") == []


@pytest.mark.parametrize("rel", ["src/gen/X.java", "docs/X.java", "src/p/notes.txt", "../X.java"])
def test_only_cataloged_paths_inside_the_repo_count(repo, rel):
    assert findings(repo, rel=rel) == []


def test_no_vector_index_means_silence_not_keyword_guesses(repo):
    assert findings(repo, vector_hits=lambda terms: None) == []


def test_the_file_being_written_never_matches_itself(repo):
    assert findings(repo, vector_hits=lambda t: ([hit(path="src/p/CardHider.java")], 0.7)) == []


def test_weak_hits_are_never_reported(repo):
    assert findings(repo, vector_hits=lambda t: ([hit(weak=True)], 0.7)) == []


def test_each_path_is_raised_once_per_session(repo):
    config = load_config(repo / ".apropo.toml")
    assert first_time(config, "s1", "src/p/A.java")
    assert not first_time(config, "s1", "src/p/A.java")
    assert first_time(config, "s2", "src/p/A.java")


def test_a_planted_symlink_is_never_written_through(repo, tmp_path_factory):
    config = load_config(repo / ".apropo.toml")
    victim = tmp_path_factory.mktemp("victim") / "bashrc"
    victim.write_text("precious\n")
    cache = repo / ".apropo" / "cache"
    cache.mkdir(parents=True)
    (cache / "write-check-seen.json").symlink_to(victim)
    first_time(config, "s1", "src/p/A.java")
    assert victim.read_text() == "precious\n"


def test_a_symlinked_cache_dir_means_silence_not_a_write(repo, tmp_path_factory):
    config = load_config(repo / ".apropo.toml")
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (repo / ".apropo").mkdir()
    (repo / ".apropo" / "cache").symlink_to(elsewhere, target_is_directory=True)
    assert not first_time(config, "s1", "src/p/A.java")  # can't remember it, so don't block it
    assert list(elsewhere.iterdir()) == []


def test_a_symlinked_output_dir_means_silence_not_a_write(repo, tmp_path_factory):
    config = load_config(repo / ".apropo.toml")
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    (elsewhere / "cache").mkdir()
    (repo / ".apropo").symlink_to(elsewhere, target_is_directory=True)
    assert not first_time(config, "s1", "src/p/A.java")
    assert list((elsewhere / "cache").iterdir()) == []


def test_repo_relative_is_lexical(repo, tmp_path):
    config = load_config(repo / ".apropo.toml")
    assert repo_relative(config, repo / "src" / "x" / ".." / "p" / "A.java") == "src/p/A.java"
    assert repo_relative(config, repo.parent / "elsewhere" / "A.java") is None


# --- The CLI entry the plugin calls ---


def run_hook(monkeypatch, capsys, payload):
    monkeypatch.setattr(cli, "_hook_vector_hits", lambda config, types: strong)
    monkeypatch.setattr("sys.stdin", io.StringIO(payload if isinstance(payload, str) else json.dumps(payload)))
    assert cli.main(["hook", "pre-write"]) == 0
    out = capsys.readouterr().out
    return json.loads(out) if out.strip() else None


def payload(repo, rel="src/p/CardHider.java", session="s1"):
    return {"session_id": session, "tool_name": "Write", "cwd": str(repo),
            "tool_input": {"file_path": str(repo / rel), "content": NEW}}


def test_hook_denies_once_with_the_candidates_then_lets_the_write_through(repo, monkeypatch, capsys):
    first = run_hook(monkeypatch, capsys, payload(repo))["hookSpecificOutput"]
    assert first["permissionDecision"] == "deny"  # never "allow": that would skip the user's prompt
    assert "Archiver — src/p/Archiver.java:4" in first["permissionDecisionReason"]
    assert run_hook(monkeypatch, capsys, payload(repo)) is None


def test_hook_is_off_unless_the_repo_turns_it_on(repo, monkeypatch, capsys):
    (repo / ".apropo.toml").write_text(CONFIG)
    assert run_hook(monkeypatch, capsys, payload(repo)) is None


@pytest.mark.parametrize("bad", ["", "not json", "[]", json.dumps({"tool_name": "Write", "tool_input": {}})])
def test_hook_never_fails_a_write(repo, monkeypatch, capsys, bad):
    assert run_hook(monkeypatch, capsys, bad) is None
