"""Embedders: turn catalog entries and queries into unit vectors.

Two kinds, chosen in the user's settings (see ``settings.py``):

- ``OllamaEmbedder`` posts to an Ollama server's ``/api/embed``. Fast when the
  server has a GPU; needs the network.
- ``LocalEmbedder`` runs an ONNX model in-process through fastembed (the
  optional ``codemap[local]`` extra). Works anywhere; the model downloads once
  into ``$XDG_CACHE_HOME/codemap/models``.

Both sort texts by length before batching. Batches pad to their longest text,
so mixing a one-line name with a long summary wastes most of the batch; sorting
made a cold embed of toodoo 2.5x faster (measured 2026-12-10).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Protocol

import numpy as np

from codemap.settings import EmbedderSettings

# Some models are trained with a prefix that says which side of the search a
# text is on. Matched by substring of the model name; (query, document).
_PREFIXES = {
    "nomic-embed-text": ("search_query: ", "search_document: "),
    "mxbai-embed": ("Represent this sentence for searching relevant passages: ", ""),
}


class EmbedderUnavailable(Exception):
    """The embedder can't be reached or loaded; search falls back to keywords."""


class Embedder(Protocol):
    id: str  # names the backend and model; vectors from different ids never mix

    def embed_documents(self, texts: list[str]) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


def _prefixes(model: str) -> tuple[str, str]:
    for key, pair in _PREFIXES.items():
        if key in model:
            return pair
    return "", ""


def _normalize(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=-1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)


def _by_length(texts: list[str], batch: int, run: Callable[[list[str]], list]) -> np.ndarray:
    """Embed in length-sorted batches; return rows in the original order."""
    if not texts:
        return np.zeros((0, 0), dtype=np.float32)
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    rows: list = []
    for start in range(0, len(order), batch):
        rows.extend(run([texts[i] for i in order[start:start + batch]]))
    out = np.empty((len(texts), len(rows[0])), dtype=np.float32)
    out[order] = np.asarray(rows, dtype=np.float32)
    return _normalize(out)


class OllamaEmbedder:
    BATCH = 64
    TIMEOUT = 60

    def __init__(self, url: str, model: str):
        self.url = url.rstrip("/")
        self.model = model
        self.id = f"ollama:{model}"
        self._query_prefix, self._doc_prefix = _prefixes(model)

    def _post(self, texts: list[str]) -> list:
        body = json.dumps({"model": self.model, "input": texts, "truncate": True}).encode()
        request = urllib.request.Request(
            f"{self.url}/api/embed", body, {"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.TIMEOUT) as response:
                vectors = json.load(response)["embeddings"]
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:200]
            raise EmbedderUnavailable(f"Ollama at {self.url}: HTTP {e.code}: {detail}") from e
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise EmbedderUnavailable(f"Ollama at {self.url}: {e}") from e
        if len(vectors) != len(texts):
            raise EmbedderUnavailable(f"Ollama at {self.url}: sent {len(texts)} texts, got {len(vectors)} vectors")
        return vectors

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        return _by_length([self._doc_prefix + t for t in texts], self.BATCH, self._post)

    def embed_query(self, text: str) -> np.ndarray:
        return _normalize(self._post([self._query_prefix + text])[0])

    def check(self) -> str:
        """Confirm the server answers and has the model; return a one-line status."""
        self.embed_query("codemap")
        return f"Ollama at {self.url}, model {self.model}"


def model_cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "codemap" / "models"


class LocalEmbedder:
    BATCH = 32

    def __init__(self, model: str):
        self.model_name = model
        self.id = f"local:{model}"
        self._model = None

    def _load(self):
        if self._model is None:
            try:
                from fastembed import TextEmbedding
            except ImportError as e:
                raise EmbedderUnavailable(
                    "the local embedder is not installed: pip install 'codemap[local]'"
                ) from e
            try:
                self._model = TextEmbedding(self.model_name, cache_dir=str(model_cache_dir()))
            except Exception as e:  # unknown model, download failure, corrupt cache
                raise EmbedderUnavailable(f"local model {self.model_name}: {e}") from e
        return self._model

    def embed_documents(self, texts: list[str]) -> np.ndarray:
        model = self._load()
        return _by_length(texts, self.BATCH, lambda batch: list(model.embed(batch, batch_size=self.BATCH)))

    def embed_query(self, text: str) -> np.ndarray:
        # query_embed adds whatever query prefix the model was trained with.
        return _normalize(next(iter(self._load().query_embed([text]))))

    def check(self) -> str:
        self.embed_query("codemap")
        return f"local model {self.model_name} (cached in {model_cache_dir()})"


def make_embedder(settings: EmbedderSettings) -> Embedder | None:
    if settings.kind == "ollama":
        return OllamaEmbedder(settings.url, settings.model)
    if settings.kind == "local":
        return LocalEmbedder(settings.model)
    return None
