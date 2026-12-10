"""``codemap check``: the coverage gate and the new-code rule, against real git repos."""

import subprocess
import textwrap
from pathlib import Path

import pytest

from codemap.build import language_of
from codemap.check import CheckResult, Missing, format_result
from codemap.cli import main
from codemap.config import load_config

DOCUMENTED = '''\
package app;

/** Keeps the old records. */
public class Old {
    /** Loads a record by id. */
    public String load(int id) { return ""; }

    public void legacy() {}
}
'''


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
        cwd=root, check=True, capture_output=True, text=True,
    ).stdout


def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(textwrap.dedent(text))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repo whose main branch has one Java class with an undocumented legacy method."""
    root = tmp_path / "repo"
    root.mkdir()
    write(root, ".codemap.toml", '''\
        [project]
        name = "demo"

        [check]
        min_type_coverage = 0.5

        [[source]]
        path = "src"
        language = "java"
    ''')
    write(root, ".gitignore", ".codemap/\n")
    write(root, "src/app/Old.java", DOCUMENTED)
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    git(root, "checkout", "-q", "-b", "feature")
    monkeypatch.chdir(root)
    return root


def run(capsys, *args):
    code = main(["check", *args])
    out = capsys.readouterr()
    return code, out.out + out.err


def test_passes_on_an_unchanged_branch(repo, capsys):
    code, out = run(capsys, "--base", "main")
    assert code == 0, out
    assert "passed" in out and "every public type and method added since main has a summary" in out


def test_existing_undocumented_method_is_not_new(repo, capsys):
    # Editing a file that already had an undocumented method must not blame the editor for it.
    text = DOCUMENTED.replace('return "";', 'return "x";')
    write(repo, "src/app/Old.java", text)
    git(repo, "commit", "-qam", "edit")
    code, out = run(capsys, "--base", "main")
    assert code == 0, out


def test_new_undocumented_method_fails_with_its_location(repo, capsys):
    text = DOCUMENTED.replace("    public void legacy() {}\n",
                              "    public void legacy() {}\n\n    public int added(int x) { return x; }\n")
    write(repo, "src/app/Old.java", text)
    git(repo, "commit", "-qam", "add method")
    code, out = run(capsys, "--base", "main")
    assert code == 1
    assert "1 new public types or methods without a summary" in out
    assert "src/app/Old.java:10  Old.added(int x)" in out
    assert "legacy" not in out


def test_new_untracked_file_counts_before_commit(repo, capsys):
    write(repo, "src/app/Fresh.java", '''\
        package app;

        public class Fresh {
            /** Says hello. */
            public String hello() { return "hi"; }
        }
    ''')
    code, out = run(capsys, "--base", "main")
    assert code == 1
    assert "src/app/Fresh.java:3  class Fresh" in out
    assert "hello" not in out


def test_renamed_file_keeps_its_old_members(repo, capsys):
    git(repo, "mv", "src/app/Old.java", "src/app/Kept.java")
    git(repo, "commit", "-qm", "rename")
    code, out = run(capsys, "--base", "main")
    assert code == 0, out


def test_splitting_a_file_moves_code_without_adding_it(repo, capsys):
    # legacy() moves to a new class in a new file, and Old.java is deleted: nothing new was written.
    write(repo, "src/app/Legacy.java", '''\
        package app;

        /** What is left of the old records. */
        public class Legacy {
            public void legacy() {}
        }
    ''')
    git(repo, "rm", "-q", "src/app/Old.java")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "split")
    code, out = run(capsys, "--base", "main")
    assert code == 0, out


def test_coverage_below_minimum_fails(repo, capsys):
    for i in range(3):
        write(repo, f"src/app/Bare{i}.java", f"package app;\n\npublic class Bare{i} {{}}\n")
    code, out = run(capsys)
    assert code == 1
    assert "type coverage 25% (1 of 4) is below the 50% minimum" in out
    assert "min_type_coverage" in out  # the hint for existing codebases


def test_unknown_base_ref_is_a_usage_error(repo, capsys):
    code, out = run(capsys, "--base", "no-such-branch")
    assert code == 2
    assert "not found" in out and "fetch-depth: 0" in out


def test_option_like_base_ref_is_refused(repo, capsys):
    code, out = run(capsys, "--base=--output=/tmp/x")
    assert code == 2 and "invalid base ref" in out


def test_unparseable_files_fail_the_check(repo, capsys, monkeypatch):
    import codemap.cli as cli

    real = cli.build

    def broken(config, **kw):
        result = real(config, **kw)
        result.errors.append(("src/app/Bad.java", "boom"))
        return result

    monkeypatch.setattr(cli, "build", broken)
    code, out = run(capsys)
    assert code == 1 and "could not be parsed" in out and "src/app/Bad.java" in out


def test_config_root_below_git_top(tmp_path, monkeypatch, capsys):
    # A .codemap.toml in a subdirectory of the git repo: paths are relative to the config root.
    top = tmp_path / "mono"
    root = top / "svc"
    root.mkdir(parents=True)
    write(root, ".codemap.toml", '[project]\nname = "svc"\n\n[[source]]\npath = "src"\nlanguage = "java"\n')
    write(root, "src/app/Old.java", DOCUMENTED)
    write(top, "other/Elsewhere.java", "public class Elsewhere {}\n")
    git(top, "init", "-q", "-b", "main")
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "base")
    write(root, "src/app/New.java", "package app;\n\npublic class New {}\n")
    write(top, "other/Also.java", "public class Also {}\n")  # outside the config root: ignored
    monkeypatch.chdir(root)
    code, out = run(capsys, "--base", "main")
    assert code == 1
    assert "src/app/New.java:3  class New" in out
    assert "Also" not in out


def test_language_of_matches_discover_rules(repo):
    config = load_config(repo / ".codemap.toml")
    assert language_of(config, "src/app/Old.java") == "java"
    assert language_of(config, "src/app/readme.md") is None
    assert language_of(config, "elsewhere/Old.java") is None
    assert language_of(config, "src/node_modules/x/Y.java") is None
    assert language_of(config, "src/.hidden/Y.java") is None


def test_github_annotations():
    r = CheckResult(10, 5, 0.9, [Missing("src/A.java", 7, "A.run()")], base="main")
    out = format_result(r, github=True)
    assert "::error file=src/A.java,line=7,title=codemap::A.run() has no doc comment summary" in out
    assert "::error title=codemap::type coverage 50% is below the 90% minimum" in out
    assert "::error" not in format_result(r)


def test_verdict_agrees_with_the_percentage_shown():
    # 89.99% is shown as "90%": it must not then be reported as below a 90% minimum.
    assert CheckResult(10000, 8999, 0.90).coverage_ok is True
    assert CheckResult(1000, 899, 0.90).coverage_ok is False  # 89.9%, shown as such
