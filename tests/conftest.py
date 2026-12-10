import pytest


@pytest.fixture(autouse=True)
def isolated_user_settings(tmp_path_factory, monkeypatch):
    """Every test gets empty user settings, its own model cache, and the embedder off.

    Without this, a developer's ~/.config/apropo or an installed fastembed would
    change what `apropo search` does under test, and the hook would start real
    background embed jobs. Tests that want an embedder set APROPO_EMBEDDER.
    """
    home = tmp_path_factory.mktemp("user")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "cache"))
    monkeypatch.setenv("APROPO_EMBEDDER", "none")
    for var in ("APROPO_EMBED_URL", "APROPO_EMBED_MODEL"):
        monkeypatch.delenv(var, raising=False)
