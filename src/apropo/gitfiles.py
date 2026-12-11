"""A repo's git worktrees, read from git's own files.

Never by running git: the repo may be hostile, and its config can make git run
commands. Paths are handled lexically, like the rest of apropo's repo paths.
"""

from __future__ import annotations

import os
from pathlib import Path

MAX_WORKTREES = 32  # enough for any real repo; bounds the work if a repo lists thousands


def _read_pointer(path: Path, prefix: str = "") -> str | None:
    """The one-line path git keeps in ``path`` (a ``.git`` file, ``commondir``, ``gitdir``)."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not text.startswith(prefix):
        return None
    return text[len(prefix):].strip() or None


def _norm(path: Path | str) -> str:
    return os.path.normpath(os.path.abspath(path))


def git_top(start: Path) -> Path | None:
    """The checkout ``start`` lies in: the nearest directory at or above it with a ``.git``."""
    start = Path(_norm(start))
    for directory in (start, *start.parents):
        if (directory / ".git").exists():
            return directory
    return None


def _common_dir(top: Path) -> Path | None:
    """The repository's shared git directory, from the checkout's ``.git`` dir or file."""
    dot = top / ".git"
    if dot.is_dir():
        return dot
    gitdir = _read_pointer(dot, "gitdir:")  # a linked worktree: .git is a file
    if gitdir is None:
        return None
    gitdir_path = top / gitdir  # an absolute gitdir replaces top
    common = _read_pointer(gitdir_path / "commondir")
    if common is None:
        return None
    return Path(os.path.normpath(gitdir_path / common))  # git writes it relative: ../..


def worktree_tops(top: Path) -> list[Path]:
    """Every checkout of the repository ``top`` belongs to, ``top`` included (if git lists it)."""
    common = _common_dir(top)
    if common is None:
        return []
    tops = [common.parent] if common.name == ".git" else []  # the main checkout (none if bare)
    try:
        linked = sorted((common / "worktrees").iterdir())[:MAX_WORKTREES]
    except OSError:
        linked = []
    for entry in linked:
        dot_git = _read_pointer(entry / "gitdir")  # the worktree's own .git file
        if dot_git and Path(dot_git).is_absolute():
            tops.append(Path(dot_git).parent)
    return tops


def same_repository(session_dir: Path, path: Path) -> bool:
    """Whether ``path`` lies in the checkout ``session_dir`` lies in, or in another worktree of its repository.

    Asked of the session's repository, not of ``path``'s: any directory can hold
    a ``.git`` file pointing at a trusted repository's git dir, but only git
    lists a real worktree under that repository's ``worktrees/``.
    """
    session_top, top = git_top(session_dir), git_top(path)
    if session_top is None or top is None:
        return False
    here = _norm(top)
    return here == _norm(session_top) or any(here == _norm(t) for t in worktree_tops(session_top))
