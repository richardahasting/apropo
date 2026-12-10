import pytest


@pytest.fixture(autouse=True)
def isolated_user_settings(tmp_path_factory, monkeypatch):
    """Every test gets empty user settings, its own model cache, and the embedder off.

    Without this, a developer's ~/.config/codemap or an installed fastembed would
    change what `codemap search` does under test, and the hook would start real
    background embed jobs. Tests that want an embedder set CODEMAP_EMBEDDER.
    """
    home = tmp_path_factory.mktemp("user")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(home / "cache"))
    monkeypatch.setenv("CODEMAP_EMBEDDER", "none")
    for var in ("CODEMAP_EMBED_URL", "CODEMAP_EMBED_MODEL"):
        monkeypatch.delenv(var, raising=False)
