"""The write-time check: the mechanism around the interruption policy."""

import io
import json
import os
import shutil
from pathlib import Path

import pytest

from apropo import cli
from apropo.config import load_config
from apropo.hook import first_time, new_file_findings, repo_relative, select_matches, trial_log_path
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


def hit(path="src/p/Archiver.java", score=0.9, weak=False, title="Archiver"):
    return Hit(score, "class", title, path, 4, "Archives a card.", f"{path}:4:{title}", weak)


def strong(terms):
    return [hit(), hit(score=0.88, title="ArchiveController")], 0.7


def findings(repo, rel="src/p/CardHider.java", content=NEW, vector_hits=strong):
    return new_file_findings(load_config(repo / ".apropo.toml"), str(repo / rel), content, vector_hits)


def test_a_new_file_that_resembles_existing_code_is_found(repo):
    [f] = findings(repo)
    assert f.new.name == "CardHider" and [h.title for h in f.matches] == ["Archiver", "ArchiveController"]


def test_an_existing_file_is_an_overwrite_not_a_new_file(repo):
    assert findings(repo, rel="src/p/Archiver.java") is None


@pytest.mark.parametrize("rel", ["src/gen/X.java", "docs/X.java", "src/p/notes.txt", "../X.java"])
def test_only_cataloged_paths_inside_the_repo_count(repo, rel):
    assert findings(repo, rel=rel) is None


def test_no_vector_index_means_silence_not_keyword_guesses(repo):
    assert findings(repo, vector_hits=lambda terms: None) is None


def test_the_file_being_written_never_matches_itself(repo):
    same = lambda t: ([hit(path="src/p/CardHider.java"), hit(path="src/p/CardHider.java", score=0.89)], 0.7)
    assert findings(repo, vector_hits=same) == []


def test_weak_hits_are_never_reported(repo):
    assert findings(repo, vector_hits=lambda t: ([hit(weak=True), hit(weak=True)], 0.7)) == []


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


# --- The interruption policy, on the cases measured on toodoo (floor 0.732) ---

TOODOO_FLOOR = 0.732


@pytest.mark.parametrize("case, scores, fires", [
    ("CardHider vs archive (duplicate)", [0.861, 0.837, 0.834, 0.822], True),
    ("DueDateFormatter vs date code (duplicate)", [0.839, 0.835, 0.831, 0.826], True),
    ("SlugGenerator vs share tokens (neighbour)", [0.853, 0.809, 0.798, 0.796], False),
    ("WebhookRetryPolicy vs URL policy (neighbour)", [0.847, 0.814, 0.801, 0.791], False),
    ("LunarPhase vs date utils (off topic)", [0.760, 0.746, 0.734, 0.728], False),
])
def test_policy_on_measured_cases(case, scores, fires):
    hits = [hit(score=s, title=f"h{i}", weak=s < TOODOO_FLOOR) for i, s in enumerate(scores)]
    assert bool(select_matches(None, hits, TOODOO_FLOOR)) is fires, case


def test_policy_without_a_floor_stays_quiet():
    assert select_matches(None, [hit(), hit(score=0.89)], None) == []


def trial_log():
    return [json.loads(line) for line in trial_log_path().read_text().splitlines()]


def test_every_check_is_logged_per_user_with_its_outcome(repo, monkeypatch, capsys):
    run_hook(monkeypatch, capsys, payload(repo))                       # stopped
    run_hook(monkeypatch, capsys, payload(repo))                       # written again: let through
    monkeypatch.setattr(cli, "_hook_vector_hits", lambda config, types: lambda t: ([], 0.7))
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload(repo, rel="src/p/Other.java"))))
    cli.main(["hook", "pre-write"])                                     # nothing like it: quiet
    log = trial_log()
    assert [e["outcome"] for e in log] == ["stopped", "retried", "quiet"]
    assert log[0]["path"] == "src/p/CardHider.java" and log[0]["repo"] == str(repo)
    assert log[0]["new"][0]["name"] == "CardHider" and log[0]["new"][0]["matches"][0]["score"] == 0.9
    assert not trial_log_path().is_relative_to(repo)  # outlives worktrees


def test_files_the_check_ignores_are_not_logged(repo, monkeypatch, capsys):
    run_hook(monkeypatch, capsys, payload(repo, rel="docs/notes.java"))
    assert not trial_log_path().exists()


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


def git(cwd, *args):
    import subprocess
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", *args],
                   cwd=cwd, check=True, capture_output=True, timeout=30)


@pytest.fixture
def main_checkout(repo, tmp_path_factory, monkeypatch):
    """``repo`` becomes a linked worktree of a main checkout, where the session started."""
    main = tmp_path_factory.mktemp("main") / "toodoo"
    main.mkdir()
    git(main, "init", "-q")
    git(main, "commit", "-q", "--allow-empty", "-m", "start")
    for child in repo.iterdir():  # move the fixture into main; the worktree is then made where it was
        shutil.move(child, main / child.name)
    repo.rmdir()
    git(main, "add", ".")
    git(main, "commit", "-qm", "fixture")
    git(main, "worktree", "add", "-q", "--detach", str(repo))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(main))
    return main


def session_in(main, p):
    return {**p, "cwd": str(main)}


def test_a_session_in_the_main_checkout_is_checked_in_its_worktrees(repo, main_checkout, monkeypatch, capsys):
    out = run_hook(monkeypatch, capsys, session_in(main_checkout, payload(repo)))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_another_repos_config_does_not_switch_the_check_on(repo, monkeypatch, capsys, tmp_path_factory):
    # `repo` is someone else's clone with the check on; the session lives elsewhere.
    session = tmp_path_factory.mktemp("mine")
    git(session, "init", "-q")
    git(repo, "init", "-q")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(session))
    assert run_hook(monkeypatch, capsys, session_in(session, payload(repo))) is None


def test_a_forged_worktree_link_is_not_trusted(repo, main_checkout, monkeypatch, capsys, tmp_path_factory):
    # Any directory can claim to be a worktree; only the main checkout's git dir lists real ones.
    forged = tmp_path_factory.mktemp("forged")
    (forged / "src" / "p").mkdir(parents=True)
    (forged / ".apropo.toml").write_text((repo / ".apropo.toml").read_text())
    (forged / "src" / "p" / "Archiver.java").write_text(EXISTING)
    (forged / ".git").write_text((repo / ".git").read_text())  # the real worktree's own link
    assert run_hook(monkeypatch, capsys, session_in(main_checkout, payload(forged))) is None


PRE_WRITE = Path(__file__).parent.parent / "plugin" / "hooks" / "pre-write.sh"


@pytest.fixture
def wrapper(tmp_path_factory, monkeypatch):
    """Run plugin/hooks/pre-write.sh with a stand-in ``apropo`` that records what reached it."""
    bin_dir = tmp_path_factory.mktemp("bin")
    record = bin_dir / "record"
    fake = bin_dir / "apropo"
    fake.write_text(f'#!/bin/sh\n{{ pwd; cat; }} > "{record}"\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")

    def run(stdin, session_dir):
        import subprocess
        record.unlink(missing_ok=True)
        done = subprocess.run(["bash", str(PRE_WRITE)], input=stdin, text=True, capture_output=True,
                              env={**os.environ, "CLAUDE_PROJECT_DIR": str(session_dir)}, timeout=30)
        assert done.returncode == 0
        return record.read_text().split("\n", 1) if record.exists() else None
    return run


def test_wrapper_hands_a_worktree_file_to_apropo_from_its_repo(repo, wrapper, tmp_path_factory):
    text = json.dumps(payload(repo))
    cwd, stdin = wrapper(text, tmp_path_factory.mktemp("main-checkout"))
    assert cwd == str(repo) and stdin == text


@pytest.mark.parametrize("case", ["write check off", "outside any repo", "relative path", "escaped path"])
def test_wrapper_starts_nothing_when_there_is_nothing_to_check(repo, wrapper, case, tmp_path_factory):
    p = payload(repo)
    if case == "write check off":
        (repo / ".apropo.toml").write_text(CONFIG)
    elif case == "outside any repo":
        p["tool_input"]["file_path"] = str(tmp_path_factory.mktemp("plain") / "X.java")
    elif case == "relative path":
        p["tool_input"]["file_path"] = "src/p/CardHider.java"
    else:
        p["tool_input"]["file_path"] = str(repo / 'src/p/Card"Hider.java')
    assert wrapper(json.dumps(p), repo) is None


@pytest.mark.parametrize("bad", ["", "not json", "[]", json.dumps({"tool_name": "Write", "tool_input": {}})])
def test_hook_never_fails_a_write(repo, monkeypatch, capsys, bad):
    assert run_hook(monkeypatch, capsys, bad) is None
