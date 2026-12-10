"""Walk the configured sources, extract symbols, and write the map."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from .cache import Cache
from .config import Config, matches
from .extract import EXTENSIONS, EXTRACTORS
from .model import Symbol
from .render import write_outputs

# Never descend into these, whatever the config says.
PRUNE_DIRS = {".git", "node_modules", ".codemap", "__pycache__", ".venv", "target", "dist", "build"}


@dataclass
class BuildResult:
    symbols: list[Symbol]
    module_descriptions: dict[str, str]
    files: int
    parsed: int
    seconds: float
    warnings: list[str] = field(default_factory=list)


def iter_source_files(cfg: Config):
    """Yield (source, absolute path, repo-relative posix path) for every file in scope."""
    for source in cfg.sources:
        base = cfg.root / source.path
        if not base.is_dir():
            yield source, None, f"source path not found: {source.path}"
            continue
        exts = EXTENSIONS[source.language]
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in PRUNE_DIRS)
            for fn in sorted(filenames):
                if not fn.endswith(exts):
                    continue
                full = Path(dirpath) / fn
                rel_root = full.relative_to(cfg.root).as_posix()
                rel_src = full.relative_to(base).as_posix()
                if matches(rel_root, source.exclude) or matches(rel_src, source.exclude):
                    continue
                yield source, full, rel_root


def build(cfg: Config, timestamp: str | None = None) -> BuildResult:
    started = time.perf_counter()
    cache = Cache(
        cfg.output_path / "cache" / "files.json",
        Cache.make_fingerprint(cfg.include_private),
    )
    symbols: list[Symbol] = []
    descriptions: dict[str, str] = {}
    warnings: list[str] = []
    files = 0
    for source, full, rel in iter_source_files(cfg):
        if full is None:
            warnings.append(rel)
            continue
        files += 1
        extractor = EXTRACTORS[source.language]

        def run(data: bytes, _rel=rel, _ex=extractor):
            return _ex(data, _rel, include_private=cfg.include_private)

        try:
            result = cache.get_or_extract(f"{source.language}:{rel}", full, run)
        except Exception as e:  # one bad file must not sink the whole map
            warnings.append(f"{rel}: {type(e).__name__}: {e}")
            continue
        symbols.extend(result.symbols)
        if result.module_description:
            module, desc = result.module_description
            descriptions[module] = desc
    cache.save()
    seconds = time.perf_counter() - started
    result = BuildResult(symbols, descriptions, files, cache.misses, seconds, warnings)
    write_outputs(cfg, result, timestamp)
    return result
