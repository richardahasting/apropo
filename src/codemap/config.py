"""Load and validate .codemap.toml."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from .extract import DEFAULT_EXCLUDES, EXTRACTORS

CONFIG_NAME = ".codemap.toml"


class ConfigError(Exception):
    pass


@dataclass
class Source:
    path: str
    language: str
    exclude: list[str] = field(default_factory=list)


@dataclass
class Config:
    root: Path
    name: str
    sources: list[Source]
    output_dir: str = ".codemap"
    max_index_lines: int = 300
    include_private: bool = False
    min_type_coverage: float = 0.9

    @property
    def output_path(self) -> Path:
        return self.root / self.output_dir


def find_root(start: Path) -> Path | None:
    """Walk up from ``start`` to the nearest directory holding a .codemap.toml."""
    start = start.resolve()
    for d in (start, *start.parents):
        if (d / CONFIG_NAME).is_file():
            return d
    return None


def load(root: Path) -> Config:
    path = root / CONFIG_NAME
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"no {CONFIG_NAME} in {root}") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: {e}") from None

    project = data.get("project", {})
    sources = []
    for i, s in enumerate(data.get("source", [])):
        if "path" not in s:
            raise ConfigError(f"[[source]] #{i + 1} is missing 'path'")
        lang = s.get("language")
        if lang not in EXTRACTORS:
            raise ConfigError(
                f"[[source]] {s['path']!r}: language must be one of {sorted(EXTRACTORS)}, got {lang!r}"
            )
        excludes = list(DEFAULT_EXCLUDES[lang]) + list(s.get("exclude", []))
        sources.append(Source(path=s["path"].rstrip("/"), language=lang, exclude=excludes))
    if not sources:
        raise ConfigError(f"{path}: define at least one [[source]]")

    out = data.get("output", {})
    ext = data.get("extract", {})
    chk = data.get("check", {})
    return Config(
        root=root,
        name=project.get("name", root.name),
        sources=sources,
        output_dir=out.get("dir", ".codemap"),
        max_index_lines=int(out.get("max_index_lines", 300)),
        include_private=bool(ext.get("include_private", False)),
        min_type_coverage=float(chk.get("min_type_coverage", 0.9)),
    )


@lru_cache(maxsize=512)
def _glob_regex(pattern: str) -> re.Pattern:
    """Translate a glob with ``**`` support into a regex over posix paths."""
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches(path: str, patterns: list[str]) -> bool:
    return any(_glob_regex(p).match(path) for p in patterns)
