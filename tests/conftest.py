import os
from pathlib import Path

import pytest

# The grammar pack caches its parsers under $XDG_CACHE_HOME. Each test gets an
# empty cache dir (below), but its grammar dir links to the real one, read here
# before any test changes the environment: otherwise every run downloads the
# grammars from GitHub and the suite fails offline, or when GitHub has a bad
# moment.
GRAMMAR_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "tree-sitter-language-pack"


@pytest.fixture(autouse=True)
def isolated_user_settings(tmp_path_factory, monkeypatch):
    """Every test gets empty user settings, its own model cache, and the embedder off.

    Only the tree-sitter grammars are shared with the real user cache (see GRAMMAR_CACHE).

    Without this, a developer's ~/.config/apropo or an installed fastembed would
    change what `apropo search` does under test, and the hook would start real
    background embed jobs. Tests that want an embedder set APROPO_EMBEDDER.
    """
    home = tmp_path_factory.mktemp("user")
    GRAMMAR_CACHE.mkdir(parents=True, exist_ok=True)
    (home / "cache").mkdir()
    (home / "cache" / GRAMMAR_CACHE.name).symlink_to(GRAMMAR_CACHE, target_is_directory=True)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "cache"))
    monkeypatch.setenv("APROPO_EMBEDDER", "none")
    for var in ("APROPO_EMBED_URL", "APROPO_EMBED_MODEL"):
        monkeypatch.delenv(var, raising=False)
