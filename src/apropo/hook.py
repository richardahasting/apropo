"""The optional write-time check: before a new source file is written, look for
existing code that already does what its types do.

Runs as the plugin's PreToolUse hook on ``Write`` (``apropo hook pre-write``,
the payload on stdin). Off unless the repo's ``.apropo.toml`` sets
``[write_check] enabled = true``. It only ever speaks up for a file that
doesn't exist yet, inside a configured source, in a cataloged language, and
then only about entries that vector search ranks clearly above an off-topic
match. Without a vector index it stays quiet: keyword scores have no
calibrated floor, so they can't tell a near-duplicate from a shared word.

Each path is raised at most once per session, so writing the file again after
reading the candidates goes through.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from apropo.build import language_of
from apropo.config import Config, ConfigError
from apropo.extract import extract_source, grammar_for
from apropo.model import TypeEntry
from apropo.render import ensure_real_dir, write_atomic
from apropo.search import Hit, embedding_text

MAX_PER_TYPE = 3
SEEN_FILE = "write-check-seen.json"
SEEN_KEEP = 200  # paths remembered across sessions, newest kept


@dataclass
class Finding:
    """One new type and the existing entries that look like it."""

    new: TypeEntry
    matches: list[Hit]


def select_matches(new: TypeEntry, hits: list[Hit], floor: float | None) -> list[Hit]:
    """Which of ``hits`` (vector-ranked, best first) are worth interrupting a write for.

    ``hits`` already excludes the file being written. Each hit has a cosine
    ``score`` and ``weak`` (True when it scores no better than an off-topic
    query, i.e. below ``floor``). Return at most ``MAX_PER_TYPE``, or [] to stay
    quiet. This is the noise threshold: every false positive costs the model a
    blocked write and a re-read, so prefer silence when unsure.
    """
    # TODO(Richard): the interruption policy. See the request in the session.
    return [h for h in hits if not h.weak][:MAX_PER_TYPE]


def new_file_findings(config: Config, file_path: str, content: str,
                      vector_hits: Callable[[list[str]], tuple[list[Hit], float | None] | None]) -> list[Finding]:
    """Findings for a file about to be created at ``file_path`` with ``content``.

    ``vector_hits(terms)`` returns (hits best first, the index's weak floor), or
    None when there is no usable vector index.
    """
    path = Path(file_path)
    if not path.is_absolute():
        path = config.root / path
    if path.exists():
        return []  # an overwrite, not a new file
    rel = repo_relative(config, path)
    if rel is None:
        return []  # outside the repo
    language = language_of(config, rel)
    grammar = grammar_for(language, rel) if language else None
    if grammar is None:
        return []
    entries = extract_source(language, grammar, content.encode("utf-8"), rel)
    findings = []
    for entry in entries:
        result = vector_hits(embedding_text(entry.name, entry.summary, entry.signature).split())
        if result is None:
            return []  # no vector index: stay quiet rather than guess from keywords
        hits, floor = result
        hits = [h for h in hits if h.path != rel]
        matches = select_matches(entry, hits, floor)
        if matches:
            findings.append(Finding(entry, matches))
    return findings


def repo_relative(config: Config, path: Path) -> str | None:
    """``path`` relative to the repo root, or None outside it.

    Lexical, not ``resolve()``: a source directory may be a symlink, and the
    file being written doesn't exist yet.
    """
    try:
        return Path(os.path.normpath(path)).relative_to(config.root).as_posix()
    except ValueError:
        return None


def first_time(config: Config, session_id: str, rel_path: str) -> bool:
    """True the first time this session raises ``rel_path``, once that is recorded.

    If it can't be recorded, False: a check that can't remember raising a path
    would block that write forever. The cache directory and file are a cloned
    repo's to plant, so symlinks are refused (``ensure_real_dir``) and the file
    is replaced, never written through (``write_atomic``).
    """
    cache = config.output_path / "cache"
    seen_path = cache / SEEN_FILE
    try:
        ensure_real_dir(config.root, cache)  # refuses a symlink anywhere on the way, not just at the end
    except (OSError, ValueError, ConfigError):
        return False
    seen: list = []
    try:
        if not seen_path.is_symlink():
            loaded = json.loads(seen_path.read_text(encoding="utf-8"))
            seen = loaded if isinstance(loaded, list) else []
    except (OSError, ValueError):
        pass  # missing or unreadable: start a fresh list
    key = f"{session_id}:{rel_path}"
    if key in seen:
        return False
    try:
        write_atomic(seen_path, json.dumps((seen + [key])[-SEEN_KEEP:]))
    except OSError:
        return False
    return True


def format_findings(rel_path: str, findings: list[Finding]) -> str:
    """The message the model reads before deciding whether to write the file."""
    lines = [f"apropo: before creating {rel_path}, check whether existing code already does this job:"]
    for f in findings:
        lines.append(f"- new {f.new.name}{f' ({f.new.summary})' if f.new.summary else ''} resembles:")
        for h in f.matches:
            lines.append(f"    {h.title} — {h.path}:{h.line}" + (f"  {h.summary}" if h.summary else ""))
    lines.append("If one of these fits, reuse or extend it instead. If not, write the file again and it will go "
                 "through; this check runs once per file.")
    return "\n".join(lines)
