"""Per-file extraction cache so rebuilds only re-parse what changed."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import __version__
from .model import FileResult

CACHE_FORMAT = 1


class Cache:
    def __init__(self, path: Path, fingerprint: str):
        self.path = path
        self.fingerprint = fingerprint
        self.entries: dict[str, dict] = {}
        self.hits = 0
        self.misses = 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("format") == CACHE_FORMAT and data.get("fingerprint") == fingerprint:
                self.entries = data.get("files", {})
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            pass
        self._seen: set[str] = set()

    @staticmethod
    def make_fingerprint(*parts: object) -> str:
        return hashlib.sha1(repr((__version__, CACHE_FORMAT) + parts).encode()).hexdigest()

    def get_or_extract(self, key: str, file: Path, extract) -> FileResult:
        """Return the cached result for ``file`` or run ``extract(bytes)`` and cache it."""
        self._seen.add(key)
        st = file.stat()
        entry = self.entries.get(key)
        if entry and entry["mtime_ns"] == st.st_mtime_ns and entry["size"] == st.st_size:
            self.hits += 1
            return FileResult.from_dict(entry["result"])
        data = file.read_bytes()
        digest = hashlib.sha1(data).hexdigest()
        if entry and entry["sha1"] == digest:
            entry["mtime_ns"] = st.st_mtime_ns
            self.hits += 1
            return FileResult.from_dict(entry["result"])
        self.misses += 1
        result = extract(data)
        self.entries[key] = {
            "mtime_ns": st.st_mtime_ns,
            "size": st.st_size,
            "sha1": digest,
            "result": result.to_dict(),
        }
        return result

    def save(self) -> None:
        # Drop entries for files that no longer exist or are no longer in scope.
        self.entries = {k: v for k, v in self.entries.items() if k in self._seen}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"format": CACHE_FORMAT, "fingerprint": self.fingerprint, "files": self.entries}),
            encoding="utf-8",
        )
        tmp.replace(self.path)
