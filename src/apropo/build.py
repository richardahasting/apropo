"""``apropo build``: find source files, extract the changed ones, write ``.apropo/``.

Warm-build fast path (it runs at every session start, target under 1 s):
a file whose mtime and size match the cache is reused without being read.
Otherwise it is read and hashed; same content means the cached entry is reused
anyway (e.g. after a ``git checkout`` that rewrote it unchanged). Only files
whose content changed are parsed. If nothing changed and the outputs exist,
nothing is written.

The cache is disposable by design: if it is missing, unreadable, or was made by
different extractor code, the build silently starts cold.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import re
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import apropo
from apropo import render
from apropo.config import Config, ConfigError
from apropo.extract import grammar_for, extract_file, load_grammars

CACHE_RELPATH = "cache/files.json"
CACHE_FORMAT = 1
# Below this many files to parse, a process pool costs more to start than it saves.
PARALLEL_THRESHOLD = 64
MAX_WORKERS = 8
# Directories never worth descending into, whatever the config says.
_ALWAYS_SKIP_DIRS = frozenset({".git", ".hg", ".svn", "node_modules", "__pycache__", "site-packages"})


@dataclass
class BuildResult:
    files: int = 0
    parsed: int = 0
    reused: int = 0
    types: int = 0
    summarized: int = 0
    wrote: bool = False
    seconds: float = 0.0
    errors: list[tuple[str, str]] = field(default_factory=list)  # (path, message)

    @property
    def coverage(self) -> float:
        return self.summarized / self.types if self.types else 1.0


def glob_to_regex(pattern: str) -> re.Pattern[str]:
    """Compile a path glob: ``**/`` any directories, ``*`` within one segment, ``?`` one char."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def discover(config: Config) -> list[tuple[Path, str, str]]:
    """All files to catalog as (absolute path, repo-relative path, language), sorted.

    Runs on every warm build, so the per-file loop sticks to string operations:
    relative paths are computed once per directory, not once per file.
    """
    output_dir = str(config.output_path)
    root = str(config.root)
    found: dict[str, tuple[Path, str, str]] = {}
    for source in config.sources:
        # Lexical, not resolved: a symlinked source dir must still map to paths
        # under the repo root.
        base = os.path.join(root, source.path)
        if not os.path.isdir(base):
            raise ConfigError(f"source path '{source.path}' is not a directory under {config.root}")
        excludes = [glob_to_regex(g) for g in source.exclude]
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in _ALWAYS_SKIP_DIRS and not d.startswith(".")
                and os.path.join(dirpath, d) != output_dir
            )
            rel_dir = _posix_rel(dirpath, root)
            within_dir = _posix_rel(dirpath, base)
            for name in filenames:
                if grammar_for(source.language, name) is None:
                    continue
                within_source = f"{within_dir}/{name}" if within_dir else name
                if any(rx.match(within_source) for rx in excludes):
                    continue
                rel = f"{rel_dir}/{name}" if rel_dir else name
                found.setdefault(rel, (Path(dirpath, name), rel, source.language))  # first source wins
    return [found[k] for k in sorted(found)]


def language_of(config: Config, rel: str) -> str | None:
    """The language ``discover`` would catalog repo-relative ``rel`` as, or None.

    The same rules as ``discover``, for a path that may not exist on disk (a
    file deleted since a base commit, when ``check --base`` reads it from git).
    """
    output = _posix_rel(str(config.output_path), str(config.root))
    for source in config.sources:
        prefix = source.path.strip("/").replace("\\", "/")
        if prefix in ("", "."):
            within = rel
        elif rel.startswith(prefix + "/"):
            within = rel[len(prefix) + 1:]
        else:
            continue
        if any(d in _ALWAYS_SKIP_DIRS or d.startswith(".") for d in within.split("/")[:-1]):
            return None  # discover never descends into these below a source root
        if rel.startswith(output + "/"):
            return None
        if grammar_for(source.language, rel) is None:
            continue
        if any(glob_to_regex(g).match(within) for g in source.exclude):
            continue
        return source.language  # first source wins, as in discover
    return None


def _posix_rel(path: str, start: str) -> str:
    """``path`` relative to ``start`` with forward slashes; "" when they are equal."""
    rel = os.path.relpath(path, start)
    return "" if rel == "." else rel.replace(os.sep, "/")


def _fingerprint(*relpaths: str) -> str:
    """Hash of apropo's own source files (globs allowed), relative to the package."""
    package = Path(apropo.__file__).parent
    h = hashlib.blake2b(digest_size=16)
    for path in sorted(p for rel in relpaths for p in package.glob(rel)):
        h.update(path.name.encode())
        h.update(path.read_bytes())
    return h.hexdigest()


def extract_fingerprint() -> str:
    """Code that decides extraction output. A change invalidates every cached file."""
    return _fingerprint("model.py", "summary.py", "extract/*.py")


def render_fingerprint() -> str:
    """Code that decides how the map is written. A change rewrites outputs, but parses nothing."""
    return _fingerprint("render.py")


def _load_cache(path: Path, fingerprint: str) -> tuple[dict[str, dict], str | None]:
    """Cached per-file records and the renderer fingerprint the outputs were written with."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("format") == CACHE_FORMAT and data.get("fingerprint") == fingerprint:
            return data["files"], data.get("render_fingerprint")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # missing or corrupt: start cold, never fail
    return {}, None


def _extract_job(job: tuple[str, str, str]) -> tuple[str, list[dict] | None, str | None]:
    """Worker entry point. Returns plain dicts so results pickle cheaply and cache as-is."""
    language, abs_path, rel = job
    try:
        types = extract_file(language, Path(abs_path), rel)
        return rel, [dataclasses.asdict(t) for t in types], None
    except Exception as e:  # one bad file must not sink the build
        return rel, None, f"{type(e).__name__}: {e}"


def _run_jobs(jobs: list[tuple[str, str, str]]):
    if len(jobs) < PARALLEL_THRESHOLD:
        return map(_extract_job, jobs)
    workers = min(MAX_WORKERS, os.cpu_count() or 1)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_extract_job, jobs, chunksize=max(1, len(jobs) // (workers * 4))))


def build(config: Config, *, force: bool = False) -> BuildResult:
    """Bring ``config.output_path`` up to date. Raises ConfigError or GrammarUnavailable."""
    started = time.perf_counter()
    result = BuildResult()
    out = config.output_path
    cache_path = out / CACHE_RELPATH

    files = discover(config)
    result.files = len(files)
    extract_fp, render_fp = extract_fingerprint(), render_fingerprint()
    cache, rendered_with = ({}, None) if force else _load_cache(cache_path, extract_fp)
    fresh: dict[str, dict] = {}
    pending: dict[str, dict] = {}  # rel -> cache record minus "types", awaiting extraction
    jobs: list[tuple[str, str, str]] = []

    for path, rel, language in files:
        st = path.stat()
        old = cache.get(rel)
        if old and old["language"] == language and old["mtime_ns"] == st.st_mtime_ns and old["size"] == st.st_size:
            fresh[rel] = old
            continue
        digest = hashlib.blake2b(path.read_bytes(), digest_size=16).hexdigest()
        record = {"language": language, "mtime_ns": st.st_mtime_ns, "size": st.st_size, "hash": digest}
        if old and old["language"] == language and old["hash"] == digest:
            fresh[rel] = {**old, **record}
            continue
        pending[rel] = record
        jobs.append((language, str(path), rel))

    if jobs:
        load_grammars({language for language, _, _ in jobs})
        for rel, types, error in _run_jobs(jobs):
            if error is not None:
                result.errors.append((rel, error))  # not cached, so it is retried next build
            else:
                fresh[rel] = {**pending[rel], "types": types}

    result.parsed = len(jobs)
    result.reused = len(files) - len(jobs)
    all_types = [t for rel in sorted(fresh) for t in fresh[rel]["types"]]
    result.types = len(all_types)
    result.summarized = sum(t["summary"] is not None for t in all_types)

    content_changed = bool(jobs) or set(fresh) != set(cache)
    if force or content_changed or rendered_with != render_fp or not render.outputs_exist(out):
        render.write_outputs(config, all_types)
        result.wrote = True
    if result.wrote or fresh != cache:
        render.ensure_real_dir(config.root, cache_path.parent)
        render.write_atomic(
            cache_path,
            json.dumps({"format": CACHE_FORMAT, "fingerprint": extract_fp,
                        "render_fingerprint": render_fp, "files": fresh}),
        )
    result.seconds = time.perf_counter() - started
    return result
