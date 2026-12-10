"""``codemap check``: the CI gate that keeps the map honest after the backfill.

Two rules:

1. **Coverage.** The share of public types with a summary must reach
   ``[check] min_type_coverage`` (default 0.90). For an existing codebase, set
   it to today's level and raise it as the backfill goes, rather than failing
   every pull request from day one.
2. **New code** (``--base <ref>``). Every public type and method added since
   the merge base with ``<ref>`` must have a summary. New code is cheap to
   document, and it is where the map would otherwise start to rot.

"Added" is by identity, not by changed lines: the catalog of each changed file
at the merge base is compared with its catalog now, keyed by module, type and
member name. Editing an undocumented method doesn't make it new; adding one
does. (So an extra overload of an existing method name is not flagged.) Moving
code is not adding it either: a type, or a method with the same name and
signature, that existed anywhere in the base versions of the changed or deleted
files is not new, so splitting a file in two doesn't fail the check. Untracked
files count as added, so the check works before a commit too.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from codemap.build import language_of
from codemap.config import Config
from codemap.extract import extract_source, grammar_for


class GitError(Exception):
    """The base ref can't be resolved, or the repo has no usable git history."""


@dataclass
class Missing:
    path: str
    line: int
    title: str  # "class Foo" or "Foo.bar(int x): String"


@dataclass
class CheckResult:
    types: int
    summarized: int
    minimum: float
    new_missing: list[Missing] = field(default_factory=list)
    base: str | None = None

    @property
    def coverage(self) -> float:
        return self.summarized / self.types if self.types else 1.0

    @property
    def coverage_ok(self) -> bool:
        # Compare in whole tenths of a percent, so 0.8999 doesn't fail a 0.90 target
        # that the report shows as "90%".
        return round(self.coverage, 3) >= round(self.minimum, 3)

    @property
    def ok(self) -> bool:
        return self.coverage_ok and not self.new_missing


def _git(root: Path, *args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)
    except OSError as e:
        raise GitError(f"git is not available: {e}") from e
    if done.returncode != 0:
        raise GitError(done.stderr.strip() or f"git {args[0]} failed")
    return done.stdout


def _git_bytes(root: Path, *args: str) -> bytes:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    if done.returncode != 0:
        raise GitError(done.stderr.decode("utf-8", "replace").strip())
    return done.stdout


def merge_base(root: Path, ref: str) -> str:
    if not ref or ref.startswith("-"):
        raise GitError(f"invalid base ref {ref!r}")
    try:
        _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
    except GitError:
        raise GitError(f"base ref {ref!r} not found (in CI, fetch it: actions/checkout with fetch-depth: 0)") from None
    try:
        return _git(root, "merge-base", "HEAD", ref).strip()
    except GitError as e:
        raise GitError(f"no common history with {ref!r} ({e}); in CI, use fetch-depth: 0") from None


@dataclass
class _Changes:
    head: set[str]  # paths (relative to the config root) whose current catalog to inspect
    base: dict[str, str]  # path the file is cataloged under -> its path at the base (changed or deleted files)


def _changes(config: Config, base: str) -> _Changes:
    """Files added or changed since ``base``, committed or not, as paths relative to the config root.

    ``--relative`` makes git report paths relative to (and only under) the
    directory it runs in, which is the config root, even when that isn't the
    top of the git repo.
    """
    head: set[str] = set()
    base_paths: dict[str, str] = {}
    out = _git(config.root, "diff", "--relative", "--name-status", "-z", "--find-renames", base)
    fields = out.split("\0")
    i = 0
    while i < len(fields) - 1:
        status = fields[i]
        if status.startswith(("R", "C")):
            old, new = fields[i + 1], fields[i + 2]
            i += 3
        else:
            old = new = fields[i + 1]
            i += 2
        if status.startswith("D"):
            base_paths[old] = old  # adds nothing, but code may have moved out of it
            continue
        head.add(new)
        if not status.startswith("A"):
            base_paths[new] = old
    untracked = _git(config.root, "ls-files", "--others", "--exclude-standard", "-z")
    head.update(p for p in untracked.split("\0") if p)
    return _Changes({p for p in head if language_of(config, p)}, base_paths)


def _keys_at_base(config: Config, changes: _Changes, base: str) -> set[tuple]:
    keys: set[tuple] = set()
    for rel, git_path in changes.base.items():
        language = language_of(config, rel)
        grammar = grammar_for(language, rel) if language else None
        if grammar is None:
            continue
        try:
            source = _git_bytes(config.root, "show", f"{base}:./{git_path}")  # ./: relative to the root
        except GitError:
            continue  # not in the base after all
        for t in extract_source(language, grammar, source, rel):
            keys.add((t.module, t.name))
            keys.add(("moved type", t.name))
            for m in t.members:
                keys.add((t.module, t.name, m.name))
                keys.add(("moved member", m.name, m.signature))
    return keys


def new_without_summary(config: Config, catalog: dict, base: str) -> list[Missing]:
    """Public types and methods in changed files that are new since ``base`` and have no summary."""
    changes = _changes(config, base)
    if not changes.head:
        return []
    before = _keys_at_base(config, changes, base)
    missing = []
    for t in catalog["types"]:
        if t["path"] not in changes.head:
            continue
        if not t.get("summary") and not before & {(t["module"], t["name"]), ("moved type", t["name"])}:
            missing.append(Missing(t["path"], t["line"], f"{t['kind']} {t['name']}"))
        for m in t.get("members", []):
            if m.get("summary"):
                continue
            if not before & {(t["module"], t["name"], m["name"]), ("moved member", m["name"], m["signature"])}:
                missing.append(Missing(t["path"], m["line"], f"{t['name']}.{m['signature']}"))
    return sorted(missing, key=lambda m: (m.path, m.line))


def run_check(config: Config, catalog: dict, base_ref: str | None) -> CheckResult:
    types = catalog["types"]
    result = CheckResult(len(types), sum(1 for t in types if t.get("summary")), config.min_type_coverage)
    if base_ref is not None:
        base = merge_base(config.root, base_ref)
        result.base = base_ref
        result.new_missing = new_without_summary(config, catalog, base)
    return result


def _pct(x: float) -> str:
    return f"{100 * x:.1f}".rstrip("0").rstrip(".") + "%"


def format_result(r: CheckResult, *, github: bool = False) -> str:
    lines = [f"codemap check: {'passed' if r.ok else 'FAILED'}"]
    verdict = "meets" if r.coverage_ok else "is below"
    lines.append(f"  type coverage {_pct(r.coverage)} ({r.summarized} of {r.types}) {verdict} "
                 f"the {_pct(r.minimum)} minimum")
    if r.base is not None:
        if r.new_missing:
            lines.append(f"  {len(r.new_missing)} new public types or methods without a summary "
                         f"(since the merge base with {r.base}):")
            lines.extend(f"    {m.path}:{m.line}  {m.title}" for m in r.new_missing)
        else:
            lines.append(f"  every public type and method added since {r.base} has a summary")
    if not r.ok:
        lines.append("Fix: give each a doc comment whose first sentence says what it does "
                     "(/codemap-backfill can help).")
        if not r.coverage_ok:
            lines.append("For an existing codebase, set [check] min_type_coverage to today's level "
                         "in .codemap.toml and raise it as coverage grows.")
    if github:
        for m in r.new_missing:
            lines.append(f"::error file={m.path},line={m.line},title=codemap::"
                         f"{m.title} has no doc comment summary")
        if not r.coverage_ok:
            lines.append(f"::error title=codemap::type coverage {_pct(r.coverage)} is below "
                         f"the {_pct(r.minimum)} minimum")
    return "\n".join(lines)
