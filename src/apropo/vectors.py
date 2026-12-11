"""The vector index: one unit vector per catalog entry, cached under ``.apropo/cache/``.

Each embedder gets its own file (``vectors-<id hash>.npz``), so switching
between Ollama and the local model never mixes incompatible vectors, and
switching back finds the old ones still there. Inside, vectors are keyed by a
hash of the entry's embedding text: an entry whose name and summary didn't
change is never re-embedded, and identical texts share one vector.

The file is read with ``allow_pickle=False``. ``.apropo/`` sits inside a repo
that may be hostile, and a pickled array in a planted file would run code.
Anything unreadable is treated as empty, so a bad file costs a re-embed, never
a failure.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from apropo.config import Config
from apropo.embed import Embedder
from apropo.render import ensure_real_dir

CACHE_DIR = "cache"
FORMAT = 1
CHUNK = 512  # entries embedded between saves, so an interrupted run keeps its progress

# Off-topic searches, embedded against this index to calibrate what a
# meaningless match scores here. Raw cosine scores aren't comparable across
# models (jina's unrelated texts score about 0.6, other models' near 0), so a
# fixed cutoff can't work; this measures it per model and per codebase.
PROBES = (
    "zebra migration patterns", "bake sourdough bread", "quantum chromodynamics lattice",
    "medieval castle architecture", "tune a guitar", "photosynthesis in plants",
    "knit a scarf", "volcano eruption forecast", "translate latin poetry",
    "train a racing pigeon", "brew espresso at home", "orbital mechanics of comets",
    "prune a rose bush", "history of the roman senate", "choreograph a ballet", "carve a pumpkin",
)
PROBE_PERCENTILE = 90


def text_key(text: str) -> str:
    return hashlib.blake2b(text.encode("utf-8"), digest_size=10).hexdigest()


def index_path(out: Path, embedder_id: str) -> Path:
    tag = hashlib.blake2b(embedder_id.encode("utf-8"), digest_size=6).hexdigest()
    return out / CACHE_DIR / f"vectors-{tag}.npz"


def _load(path: Path, embedder_id: str) -> tuple[dict[str, np.ndarray], float | None]:
    """(vectors by text key, calibrated weak-match floor or None)."""
    try:
        with np.load(path, allow_pickle=False) as data:
            if int(data["format"]) != FORMAT or str(data["embedder"]) != embedder_id:
                return {}, None
            keys, vecs, floor = data["keys"], data["vecs"], float(data["floor"])
            if keys.ndim != 1 or vecs.ndim != 2 or len(keys) != len(vecs):
                return {}, None
            return {str(k): v for k, v in zip(keys, vecs)}, (None if np.isnan(floor) else floor)
    except Exception:  # missing, truncated, pickled, wrong shape: all mean "start over"
        return {}, None


def _save(config: Config, path: Path, embedder_id: str, store: dict[str, np.ndarray],
          floor: float | None = None) -> None:
    ensure_real_dir(config.root, path.parent)
    keys = list(store)
    vecs = np.stack([store[k] for k in keys]).astype(np.float16) if keys else np.zeros((0, 0), np.float16)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            np.savez(f, format=np.array(FORMAT), embedder=np.array(embedder_id),
                     floor=np.array(np.nan if floor is None else floor),
                     keys=np.array(keys, dtype="U20"), vecs=vecs)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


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


def _git_top(start: Path) -> Path | None:
    """The checkout ``start`` lies in: the nearest directory above it with a ``.git``."""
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
    gitdir_path = (top / gitdir) if not Path(gitdir).is_absolute() else Path(gitdir)
    common = _read_pointer(gitdir_path / "commondir")
    if common is None:
        return None
    return Path(os.path.normpath(gitdir_path / common))  # git writes it relative: ../..


def worktree_outputs(config: Config) -> list[Path]:
    """Where the other checkouts of this repo (git worktrees) keep their ``.apropo/``.

    Read from git's own files rather than by running git: the repo may be
    hostile, and its config can make git run commands.
    """
    top = _git_top(config.root)
    common = _common_dir(top) if top else None
    if top is None or common is None:
        return []
    tops = [] if common.name != ".git" else [common.parent]  # the main checkout (none if bare)
    try:
        linked = sorted((common / "worktrees").iterdir())[:MAX_WORKTREES]
    except OSError:
        linked = []
    for entry in linked:
        dot_git = _read_pointer(entry / "gitdir")  # the worktree's own .git file
        if dot_git and Path(dot_git).is_absolute():
            tops.append(Path(dot_git).parent)
    inside = config.output_path.relative_to(top)
    here = os.path.normpath(top)
    return [t / inside for t in tops if os.path.normpath(t) != here]


def borrow(config: Config, texts: list[str], embedder_id: str) -> int:
    """Fill this index's gaps from other worktrees of the same repo; returns how many vectors it took.

    Vectors are keyed by their text, so a new worktree of a cataloged repo
    already has nearly all of its vectors in the checkout it branched from.
    Copying them takes milliseconds; embedding them again takes a minute. A
    brand-new index takes its floor from where its vectors came from; the next
    ``update`` recalibrates it if anything still had to be embedded.
    """
    path = index_path(config.output_path, embedder_id)
    store, floor = _load(path, embedder_id)
    missing = {text_key(t) for t in texts} - store.keys()
    taken = 0
    for other in worktree_outputs(config):
        if not missing:
            break
        theirs, their_floor = _load(index_path(other, embedder_id), embedder_id)
        found = missing & theirs.keys()
        if not found:
            continue
        store.update((k, theirs[k]) for k in found)
        missing -= found
        taken += len(found)
        if floor is None:
            floor = their_floor
    if taken:
        _save(config, path, embedder_id, store, floor)
    return taken


@dataclass
class IndexState:
    total: int  # distinct texts the catalog needs
    missing: int


def state(config: Config, texts: list[str], embedder_id: str) -> IndexState:
    needed = {text_key(t) for t in texts}
    have, floor = _load(index_path(config.output_path, embedder_id), embedder_id)
    missing = sum(1 for k in needed if k not in have)
    if not missing and floor is None and needed:
        missing = 1  # vectors complete but never calibrated: needs an update run
    return IndexState(len(needed), missing)


@dataclass
class Loaded:
    matrix: np.ndarray | None  # rows aligned with the candidates, float32; None if incomplete
    missing: int
    floor: float | None  # scores below this are no better than an off-topic search


def matrix(config: Config, texts: list[str], embedder_id: str) -> Loaded:
    """Vectors for ``texts``, in order (``search.candidates`` order, for ranking)."""
    store, floor = _load(index_path(config.output_path, embedder_id), embedder_id)
    keys = [text_key(t) for t in texts]
    missing = len({k for k in keys if k not in store})
    if missing or not keys or floor is None:
        return Loaded(None, missing or (1 if keys else 0), floor)
    return Loaded(np.stack([store[k] for k in keys]).astype(np.float32), 0, floor)


def calibrate(embedder: Embedder, vectors: np.ndarray) -> float:
    """The score an off-topic search typically reaches against these vectors."""
    tops = [float(np.max(vectors @ embedder.embed_query(p))) for p in PROBES]
    return float(np.percentile(tops, PROBE_PERCENTILE))


@dataclass
class UpdateResult:
    total: int
    embedded: int
    seconds: float


def update(config: Config, texts: list[str], embedder: Embedder, *, borrow_first: bool = True) -> UpdateResult:
    """Embed every text that has no vector yet, drop vectors no text needs, save.

    First takes what other worktrees already embedded, unless the caller just did.
    """
    started = time.perf_counter()
    path = index_path(config.output_path, embedder.id)
    if borrow_first:
        borrow(config, texts, embedder.id)  # most of a new worktree's vectors already exist next door
    old, floor = _load(path, embedder.id)
    by_key = {text_key(t): t for t in texts}
    store = {k: v for k, v in old.items() if k in by_key}
    todo = [k for k in by_key if k not in store]
    for start in range(0, len(todo), CHUNK):
        chunk = todo[start:start + CHUNK]
        for key, vector in zip(chunk, embedder.embed_documents([by_key[k] for k in chunk])):
            store[key] = vector
        _save(config, path, embedder.id, store)  # progress survives an interrupted run
    if store and (todo or floor is None or len(store) != len(old)):
        floor = calibrate(embedder, np.stack(list(store.values())).astype(np.float32))
        _save(config, path, embedder.id, store, floor)
    return UpdateResult(len(by_key), len(todo), time.perf_counter() - started)


@contextlib.contextmanager
def exclusive(config: Config):
    """Yield True if this process got the embed lock, False if another run holds it.

    Two sessions starting at once would otherwise both embed the whole catalog.
    The lock is advisory (flock) and dies with its process, so a crash never
    leaves it stuck. Where flock doesn't exist, every caller gets the lock.
    """
    try:
        import fcntl
    except ImportError:
        yield True
        return
    directory = config.output_path / CACHE_DIR
    ensure_real_dir(config.root, directory)
    fd = os.open(directory / "embed.lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True
    finally:
        os.close(fd)
