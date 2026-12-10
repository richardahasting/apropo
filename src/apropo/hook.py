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
from datetime import datetime, timezone
from pathlib import Path

from apropo.build import language_of
from apropo.config import Config, ConfigError
from apropo.extract import extract_source, grammar_for
from apropo.model import TypeEntry
from apropo.render import ensure_real_dir, write_atomic
from apropo.search import Hit, embedding_text

MAX_PER_TYPE = 3
MIN_MARGIN = 0.08    # best hit must beat the weak floor by this much (cosine)
CLUSTER = 0.03       # hits this close to the best one count as agreeing with it
MIN_AGREEING = 2     # one lone strong hit is usually a neighbour, not a duplicate
LOG_FILE = "write-check.jsonl"  # in the user's cache dir; see trial_log_path
SEEN_FILE = "write-check-seen.json"
SEEN_KEEP = 200  # paths remembered across sessions, newest kept


@dataclass
class Finding:
    """One new type and the existing entries that look like it."""

    new: TypeEntry
    matches: list[Hit]


def select_matches(new: TypeEntry, hits: list[Hit], floor: float | None) -> list[Hit]:
    """Which of ``hits`` (vector-ranked, best first) are worth interrupting a write for.

    Both must hold, else stay quiet:

    * **Clearly on topic:** the best hit scores at least ``MIN_MARGIN`` above
      the index's weak floor (an off-topic query's score).
    * **Agreement:** at least ``MIN_AGREEING`` hits score within ``CLUSTER``
      of the best one. Real duplicates on toodoo came back as a bunch (the
      same feature in the service, controller, client and MCP layers); near
      misses came back as one strong hit and a drop.

    Measured on five toodoo cases (SPEC.md, "The write-time check"): it stops
    the two duplicates and lets the three non-duplicates through. That is a
    small sample; the trial log (``trial_log_path``) is the real test.
    """
    if floor is None or not hits or hits[0].weak or hits[0].score < floor + MIN_MARGIN:
        return []
    cluster = [h for h in hits if not h.weak and hits[0].score - h.score <= CLUSTER]
    return cluster[:MAX_PER_TYPE] if len(cluster) >= MIN_AGREEING else []


def new_file_findings(config: Config, file_path: str, content: str,
                      vector_hits: Callable[[list[str]], tuple[list[Hit], float | None] | None]
                      ) -> list[Finding] | None:
    """Findings for a file about to be created at ``file_path`` with ``content``.

    None when the file isn't one the check looks at (it exists, or is outside
    the cataloged sources) or there is no usable vector index; [] when it was
    checked and nothing is worth raising. ``vector_hits(terms)`` returns
    (hits best first, the index's weak floor), or None without an index.
    """
    path = Path(file_path)
    if not path.is_absolute():
        path = config.root / path
    if path.exists():
        return None  # an overwrite, not a new file
    rel = repo_relative(config, path)
    if rel is None:
        return None  # outside the repo
    language = language_of(config, rel)
    grammar = grammar_for(language, rel) if language else None
    if grammar is None:
        return None
    entries = extract_source(language, grammar, content.encode("utf-8"), rel)
    findings = []
    for entry in entries:
        result = vector_hits(embedding_text(entry.name, entry.summary, entry.signature).split())
        if result is None:
            return None  # no vector index: stay quiet rather than guess from keywords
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


def trial_log_path() -> Path:
    """The write check's log: per user, not per repo, so worktrees share it and it outlives them."""
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "apropo" / LOG_FILE


def log_check(config: Config, session_id: str, rel_path: str, outcome: str,
              findings: list[Finding]) -> None:
    """Append one check to the trial log (JSON lines). Best effort: never fails the hook.

    ``outcome`` is ``quiet`` (nothing worth raising), ``stopped`` (the write
    was denied with candidates) or ``retried`` (the same file written again
    after being stopped, so it went through). The false-positive rate is
    judged from the ``stopped`` entries; a ``retried`` one says the model
    looked at the candidates and wrote the file anyway.
    """
    record = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "repo": str(config.root),
        "session": session_id,
        "path": rel_path,
        "outcome": outcome,
        "new": [{"name": f.new.name, "summary": f.new.summary,
                 "matches": [{"title": h.title, "path": h.path, "line": h.line, "score": round(h.score, 3)}
                             for h in f.matches]} for f in findings],
    }
    try:
        path = trial_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record) + "\n")
    except OSError:
        pass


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
