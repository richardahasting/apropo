"""Load and validate ``.apropo.toml``, the file whose presence turns apropo on."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

CONFIG_NAME = ".apropo.toml"

# Languages with an extractor. ``typescript`` also covers .tsx; ``javascript`` covers .jsx/.mjs/.cjs.
SUPPORTED_LANGUAGES = frozenset({"java", "typescript", "javascript", "python"})


class ConfigError(Exception):
    """The config file is missing a required value or has an invalid one."""


@dataclass(frozen=True)
class Source:
    """One source tree to catalog, relative to the repo root."""

    path: str
    language: str
    exclude: tuple[str, ...] = ()


@dataclass(frozen=True)
class Config:
    """Validated settings for one repo."""

    root: Path
    project_name: str
    sources: tuple[Source, ...]
    output_dir: str = ".apropo"
    max_index_lines: int = 300
    min_type_coverage: float = 0.90
    write_check: bool = False  # the plugin's PreToolUse hook on new files (hook.py)
    languages: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "languages", frozenset(s.language for s in self.sources))

    @property
    def output_path(self) -> Path:
        return self.root / self.output_dir


def find_config(start: Path) -> Path | None:
    """Return the nearest ``.apropo.toml`` at or above ``start``, or None."""
    start = start.resolve()
    for directory in (start, *start.parents):
        candidate = directory / CONFIG_NAME
        if candidate.is_file():
            return candidate
    return None


def config_for_file(file_path: Path) -> Path | None:
    """The ``.apropo.toml`` of the repo a file belongs to: the nearest one above it.

    Lexical, unlike ``find_config``: the walk follows the path as written, not
    where symlinks point, and the file (and its directories) need not exist yet.
    A worktree finds its own config this way, whichever checkout the session
    started in.
    """
    path = Path(os.path.normpath(os.path.abspath(file_path)))
    for directory in path.parents:
        candidate = directory / CONFIG_NAME
        if candidate.is_file():
            return candidate
    return None


def _normalized(value: str) -> PurePosixPath:
    """One normalization for every path check, so no two checks can disagree."""
    return PurePosixPath(value.replace("\\", "/"))


def _inside_repo(value: str, what: str, config_path: Path) -> str:
    """Reject absolute paths and ``..``: the config may come from an untrusted repo,
    and apropo runs automatically at session start."""
    p = _normalized(value)
    if p.is_absolute() or ".." in p.parts or (value[1:2] == ":"):
        raise ConfigError(f"{config_path}: {what} must be a relative path inside the repo, got {value!r}")
    return value


def load_config(path: Path) -> Config:
    """Parse and validate a config file. Raises ConfigError on any problem."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path}: invalid TOML: {e}") from e

    if "embedder" in data:
        # The repo must not choose where its code gets sent: see settings.py.
        raise ConfigError(
            f"{path}: [embedder] can't be set in a repo's config; it belongs in the user's "
            "~/.config/apropo/config.toml"
        )

    project = data.get("project", {})
    name = project.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ConfigError(f"{path}: [project] name is required")

    raw_sources = data.get("source", [])
    if not isinstance(raw_sources, list) or not raw_sources:
        raise ConfigError(f"{path}: at least one [[source]] table is required")

    sources = []
    for i, raw in enumerate(raw_sources, start=1):
        src_path = raw.get("path")
        language = raw.get("language")
        if not isinstance(src_path, str) or not src_path:
            raise ConfigError(f"{path}: [[source]] #{i} needs a path")
        if language not in SUPPORTED_LANGUAGES:
            supported = ", ".join(sorted(SUPPORTED_LANGUAGES))
            raise ConfigError(
                f"{path}: [[source]] #{i} language {language!r} is not supported (use: {supported})"
            )
        exclude = raw.get("exclude", [])
        if not isinstance(exclude, list) or not all(isinstance(g, str) for g in exclude):
            raise ConfigError(f"{path}: [[source]] #{i} exclude must be a list of glob strings")
        _inside_repo(src_path, f"[[source]] #{i} path", path)
        sources.append(Source(path=src_path, language=language, exclude=tuple(exclude)))

    output = data.get("output", {})
    check = data.get("check", {})
    write_check = data.get("write_check", {}).get("enabled", False)
    if not isinstance(write_check, bool):
        raise ConfigError(f"{path}: [write_check] enabled must be true or false")
    output_dir = output.get("dir", ".apropo")
    root = path.parent.resolve()
    if not isinstance(output_dir, str):
        raise ConfigError(f"{path}: [output] dir must be a string")
    _inside_repo(output_dir, "[output] dir", path)
    if not _normalized(output_dir).parts or (root / output_dir).resolve() == root:
        # The repo root would get generated files, and stale-file deletion, in it.
        raise ConfigError(f"{path}: [output] dir must name a subdirectory, got {output_dir!r}")
    return Config(
        root=root,
        project_name=name.strip(),
        sources=tuple(sources),
        output_dir=output_dir,
        max_index_lines=int(output.get("max_index_lines", 300)),
        min_type_coverage=float(check.get("min_type_coverage", 0.90)),
        write_check=write_check,
    )
