"""User-level settings: which embedder ranks ``codemap search``.

These live outside the repo on purpose. ``.codemap.toml`` comes with the code,
and code can come from anyone; a repo that could set the embedder URL could
make codemap post every summary in it to a server of its choosing, at session
start, without being asked. So the embedder is chosen only by the person
running codemap: in ``$XDG_CONFIG_HOME/codemap/config.toml`` (default
``~/.config/codemap/config.toml``), overridden by environment variables.

    [embedder]
    kind = "ollama"                    # "ollama", "local", "none", or "auto" (default)

    [embedder.ollama]
    url = "http://localhost:11434"
    model = "jina/jina-embeddings-v2-base-en"

    [embedder.local]
    model = "jinaai/jina-embeddings-v2-small-en"

Each kind keeps its own settings, so switching ``kind`` (or setting
``CODEMAP_EMBEDDER`` for one command) never hands one backend's model name to
the other. ``url`` and ``model`` may also sit directly under ``[embedder]``;
they then apply only to the kind named there.

``auto`` means ``local`` when the optional local embedder is installed
(``pip install 'codemap[local]'``), otherwise ``none`` (keyword search only).
Environment: ``CODEMAP_EMBEDDER``, ``CODEMAP_EMBED_URL``, ``CODEMAP_EMBED_MODEL``.
"""

from __future__ import annotations

import importlib.util
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from codemap.config import ConfigError

KINDS = ("auto", "ollama", "local", "none")
DEFAULT_MODELS = {
    # Measured 2026-12-10 on toodoo (SPEC.md, open question 3).
    "ollama": "jina/jina-embeddings-v2-base-en",
    "local": "jinaai/jina-embeddings-v2-small-en",
}
DEFAULT_OLLAMA_URL = "http://localhost:11434"


@dataclass(frozen=True)
class EmbedderSettings:
    kind: str  # resolved: "ollama", "local" or "none", never "auto"
    model: str = ""
    url: str = ""
    source: str = "default"  # where the choice came from, for `codemap setup` / `stats`


def settings_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "codemap" / "config.toml"


def local_available() -> bool:
    return importlib.util.find_spec("fastembed") is not None


def load_embedder_settings() -> EmbedderSettings:
    """Resolve the embedder from the user's settings file and environment. Raises ConfigError."""
    path = settings_path()
    table: dict = {}
    source = "default"
    if path.is_file():
        try:
            table = tomllib.loads(path.read_text(encoding="utf-8")).get("embedder", {})
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"{path}: invalid TOML: {e}") from e
        if not isinstance(table, dict):
            raise ConfigError(f"{path}: [embedder] must be a table")
        source = str(path)

    file_kind = table.get("kind", "auto")

    def pick(env: str, key: str, default: str, kind: str) -> str:
        nonlocal source
        if os.environ.get(env):
            source = "environment"
            return os.environ[env]
        section = table.get(kind, {})
        if not isinstance(section, dict):
            raise ConfigError(f"{path}: [embedder.{kind}] must be a table")
        value = section.get(key)
        if value is None and file_kind == kind:
            value = table.get(key)
        if value is None:
            return default
        if not isinstance(value, str):
            raise ConfigError(f"{path}: [embedder] {key} must be a string")
        return value

    kind = (os.environ.get("CODEMAP_EMBEDDER") or file_kind)
    if not isinstance(kind, str):
        raise ConfigError(f"{path}: [embedder] kind must be a string")
    if os.environ.get("CODEMAP_EMBEDDER"):
        source = "environment"
    kind = kind.strip().lower()
    if kind not in KINDS:
        raise ConfigError(f"embedder kind {kind!r} is not one of {', '.join(KINDS)}")
    if kind == "auto":
        kind = "local" if local_available() else "none"
    if kind == "none":
        return EmbedderSettings("none", source=source)
    model = pick("CODEMAP_EMBED_MODEL", "model", DEFAULT_MODELS[kind], kind)
    url = pick("CODEMAP_EMBED_URL", "url", DEFAULT_OLLAMA_URL, kind).rstrip("/") if kind == "ollama" else ""
    return EmbedderSettings(kind, model=model, url=url, source=source)
