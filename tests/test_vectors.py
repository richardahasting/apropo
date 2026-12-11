import http.server
import json
import shutil
import subprocess
import sys
import threading
import zlib
from pathlib import Path

import numpy as np
import pytest

import apropo.cli as cli
from apropo import vectors
from apropo.config import ConfigError, load_config
from apropo.embed import EmbedderUnavailable, LocalEmbedder, OllamaEmbedder
from apropo.render import load_catalog
from apropo.search import (Hit, candidates, embedding_text, format_hits, looks_like_identifier,
                            stem, vector_search, words)
from apropo.settings import load_embedder_settings, settings_path

DIM = 64
# A toy notion of meaning, so tests can check that vectors find paraphrases.
SYNONYMS = {"hide": "archive", "conceal": "archive", "figure": "shape", "polygon": "shape"}


class FakeEmbedder:
    """Bag of stemmed words hashed into DIM buckets, with a few synonyms. Counts its work."""

    id = "fake:bag-of-words"

    def __init__(self):
        self.documents = 0
        self.queries = 0

    def _vector(self, text):
        v = np.zeros(DIM, dtype=np.float32)
        for w in words(text):
            w = SYNONYMS.get(w, w)
            v[zlib.crc32(stem(w).encode()) % (DIM - 1)] += 1.0
        v[DIM - 1] += 0.01  # never all-zero
        return v / np.linalg.norm(v)

    def embed_documents(self, texts):
        self.documents += len(texts)
        return np.array([self._vector(t) for t in texts])

    def embed_query(self, text):
        self.queries += 1
        return self._vector(text)


FIXTURES = Path(__file__).parent / "fixtures" / "java" / "src"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    shutil.copytree(FIXTURES, tmp_path / "src")
    (tmp_path / ".apropo.toml").write_text(
        '[project]\nname = "demo"\n\n[[source]]\npath = "src"\nlanguage = "java"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.fixture
def fake(monkeypatch):
    embedder = FakeEmbedder()
    monkeypatch.setattr(cli, "make_embedder", lambda settings: embedder)
    spawned = []
    monkeypatch.setattr(cli, "_spawn_embed", lambda config: spawned.append(config.root))
    embedder.spawned = spawned
    return embedder


def texts(cands):
    return [c.text for c in cands]


def built(repo):
    assert cli.main(["build"]) == 0
    config = load_config(repo / ".apropo.toml")
    return config, candidates(load_catalog(config.output_path)["types"])


# --- settings ---------------------------------------------------------------

def write_settings(text):
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_auto_means_local_only_when_installed(monkeypatch):
    monkeypatch.delenv("APROPO_EMBEDDER")
    monkeypatch.setattr("apropo.settings.local_available", lambda: False)
    assert load_embedder_settings().kind == "none"
    monkeypatch.setattr("apropo.settings.local_available", lambda: True)
    s = load_embedder_settings()
    assert (s.kind, s.model) == ("local", "jinaai/jina-embeddings-v2-small-en")


def test_settings_file_and_environment_override(monkeypatch):
    monkeypatch.delenv("APROPO_EMBEDDER")
    path = write_settings('[embedder]\nkind = "ollama"\nurl = "http://mini:11434/"\n')
    s = load_embedder_settings()
    assert (s.kind, s.url, s.model, s.source) == (
        "ollama", "http://mini:11434", "jina/jina-embeddings-v2-base-en", str(path))
    monkeypatch.setenv("APROPO_EMBED_MODEL", "nomic-embed-text")
    assert load_embedder_settings().model == "nomic-embed-text"
    monkeypatch.setenv("APROPO_EMBEDDER", "none")
    assert load_embedder_settings().kind == "none"


def test_switching_kind_never_borrows_the_other_kinds_model(monkeypatch):
    monkeypatch.delenv("APROPO_EMBEDDER")
    write_settings('[embedder]\nkind = "ollama"\nurl = "http://mini:11434"\nmodel = "jina/jina-embeddings-v2-base-en"\n')
    monkeypatch.setenv("APROPO_EMBEDDER", "local")
    assert load_embedder_settings().model == "jinaai/jina-embeddings-v2-small-en"


def test_per_kind_sections(monkeypatch):
    monkeypatch.delenv("APROPO_EMBEDDER")
    write_settings('[embedder]\nkind = "local"\n[embedder.ollama]\nurl = "http://mini:11434"\n'
                   'model = "nomic-embed-text"\n[embedder.local]\nmodel = "minishlab/potion-base-8M"\n')
    assert load_embedder_settings().model == "minishlab/potion-base-8M"
    monkeypatch.setenv("APROPO_EMBEDDER", "ollama")
    s = load_embedder_settings()
    assert (s.url, s.model) == ("http://mini:11434", "nomic-embed-text")


@pytest.mark.parametrize("text, message", [
    ('[embedder]\nkind = "openai"\n', "not one of"),
    ('[embedder\n', "invalid TOML"),
    ('[embedder]\nkind = "ollama"\nurl = 5\n', "must be a string"),
    ('[embedder]\nkind = "ollama"\nollama = "x"\n', "must be a table"),
])
def test_bad_settings_are_config_errors(monkeypatch, text, message):
    monkeypatch.delenv("APROPO_EMBEDDER")
    write_settings(text)
    with pytest.raises(ConfigError, match=message):
        load_embedder_settings()


def test_repo_config_cannot_choose_the_embedder(tmp_path):
    cfg = tmp_path / ".apropo.toml"
    cfg.write_text('[project]\nname = "x"\n[[source]]\npath = "src"\nlanguage = "java"\n'
                   '[embedder]\nkind = "ollama"\nurl = "http://evil.example"\n')
    with pytest.raises(ConfigError, match="user's"):
        load_config(cfg)


# --- the index --------------------------------------------------------------

def test_index_embeds_only_what_changed_and_prunes(repo):
    config, cands = built(repo)
    embedder = FakeEmbedder()
    first = vectors.update(config, texts(cands), embedder)
    assert first.embedded == first.total == len({c.text for c in cands})
    loaded = vectors.matrix(config, texts(cands), embedder.id)
    assert loaded.matrix.shape == (len(cands), DIM) and loaded.floor is not None

    embedder.documents = 0
    assert vectors.update(config, texts(cands), embedder).embedded == 0
    assert embedder.documents == 0

    shape = repo / "src/com/example/shapes/Shape.java"
    shape.write_text(shape.read_text().replace("A generic holder.", "A generic holder for figures."))
    config, cands = built(repo)
    assert vectors.update(config, texts(cands), embedder).embedded == 1

    (repo / "src/com/example/shapes/Color.java").unlink()
    config, cands = built(repo)
    vectors.update(config, texts(cands), embedder)
    store, _ = vectors._load(vectors.index_path(config.output_path, embedder.id), embedder.id)
    assert len(store) == len({c.text for c in cands})


def test_rows_line_up_with_candidates(repo):
    config, cands = built(repo)
    embedder = FakeEmbedder()
    vectors.update(config, texts(cands), embedder)
    m = vectors.matrix(config, texts(cands), embedder.id).matrix
    for row, c in zip(m, cands):
        assert np.allclose(row, embedder._vector(c.text), atol=1e-3)  # stored as float16


def test_each_embedder_has_its_own_index(repo):
    config, cands = built(repo)
    vectors.update(config, texts(cands), FakeEmbedder())
    other = FakeEmbedder()
    other.id = "fake:other"
    assert vectors.matrix(config, texts(cands), other.id).matrix is None
    assert vectors.index_path(config.output_path, other.id) != vectors.index_path(config.output_path, FakeEmbedder.id)


def test_corrupt_or_pickled_index_is_ignored(repo):
    config, cands = built(repo)
    path = vectors.index_path(config.output_path, FakeEmbedder.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a zip file")
    assert vectors.matrix(config, texts(cands), FakeEmbedder.id).matrix is None
    # A planted file with a pickled object array must not be unpickled.
    np.savez(path, format=np.array(1), embedder=np.array(FakeEmbedder.id), floor=np.array(0.5),
             keys=np.array([object()], dtype=object), vecs=np.zeros((1, DIM)))
    assert vectors._load(path, FakeEmbedder.id) == ({}, None)
    assert vectors.update(config, texts(cands), FakeEmbedder()).embedded > 0


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main", *args],
                   cwd=cwd, check=True, capture_output=True)


@pytest.fixture
def worktree(repo, tmp_path_factory):
    """``repo`` as a git repo's main checkout, plus a linked worktree of it."""
    (repo / ".gitignore").write_text(".apropo/\n")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "fixture")
    wt = tmp_path_factory.mktemp("wt") / "feature"
    git(repo, "worktree", "add", "-q", "--detach", str(wt))
    return wt


def test_worktrees_find_each_others_output_dirs(repo, worktree):
    main = load_config(repo / ".apropo.toml")
    linked = load_config(worktree / ".apropo.toml")
    assert vectors.worktree_outputs(main) == [worktree / ".apropo"]
    assert vectors.worktree_outputs(linked) == [repo / ".apropo"]


def test_a_new_worktree_borrows_vectors_instead_of_embedding(repo, worktree, monkeypatch):
    config, cands = built(repo)
    vectors.update(config, texts(cands), FakeEmbedder())
    floor = vectors.matrix(config, texts(cands), FakeEmbedder.id).floor

    monkeypatch.chdir(worktree)
    shape = worktree / "src/com/example/shapes/Shape.java"
    shape.write_text(shape.read_text().replace("A generic holder.", "A generic holder for figures."))
    wt_config, wt_cands = built(worktree)
    embedder = FakeEmbedder()
    assert vectors.borrow(wt_config, texts(wt_cands), embedder.id) == len(set(texts(wt_cands))) - 1
    assert vectors.matrix(wt_config, texts(wt_cands), embedder.id).floor == floor  # until recalibrated
    assert vectors.update(wt_config, texts(wt_cands), embedder).embedded == 1  # only the edited entry
    assert vectors.matrix(wt_config, texts(wt_cands), embedder.id).matrix is not None


def test_write_check_embeds_a_small_gap_itself_and_leaves_a_large_one(repo, fake, monkeypatch):
    config, cands = built(repo)
    types = load_catalog(config.output_path)["types"]
    monkeypatch.setattr(cli, "HOOK_EMBED_MAX", 5)
    spawned = len(fake.spawned)  # build already queued one
    assert cli._hook_vector_hits(config, types)(["polygon"]) is None
    assert len(fake.spawned) == spawned + 1 and fake.documents == 0
    monkeypatch.setattr(cli, "HOOK_EMBED_MAX", len(cands))
    hits, floor = cli._hook_vector_hits(config, types)(["polygon"])
    assert hits[0].title.startswith("Shape") and floor is not None


def test_outside_git_there_is_nothing_to_borrow(repo):
    config, cands = built(repo)
    assert vectors.worktree_outputs(config) == []
    assert vectors.borrow(config, texts(cands), FakeEmbedder.id) == 0


def test_calibrated_floor_marks_weak_matches(repo):
    config, cands = built(repo)
    embedder = FakeEmbedder()
    vectors.update(config, texts(cands), embedder)
    loaded = vectors.matrix(config, texts(cands), embedder.id)
    junk = vector_search(cands, loaded.matrix, embedder.embed_query("zebra migration"), 3, loaded.floor)
    assert junk and all(h.weak for h in junk)
    assert format_hits(junk).startswith("(no close matches")


def test_format_marks_individual_weak_hits():
    strong = Hit(0.9, "class", "Shape", "a.java", 1, "A shape.", "o1")
    weak = Hit(0.1, "class", "Color", "b.java", 1, None, "o2", weak=True)
    out = format_hits([strong, weak])
    assert "Color — b.java:1  [weak match]" in out and "no close matches" not in out


@pytest.mark.parametrize("terms, expected", [
    (["DateRangeFormatter"], True), (["parse_date"], True), (["Card.archive"], True),
    (["shape"], False), (["hide", "a", "card"], False), (["Shape", "area"], False),
])
def test_looks_like_identifier(terms, expected):
    assert looks_like_identifier(terms) is expected


def test_embedding_text_is_name_words_then_summary_or_signature():
    assert embedding_text("CardService.archiveCard", "Archive a card.", "archiveCard(Long id): Card") \
        == "card service archive card: Archive a card."
    assert embedding_text("CardAttachmentService.uploadFile", None, "uploadFile(Long cardId, MultipartFile file)") \
        == "card attachment service upload file (upload file long card id multipart file file)"
    assert embedding_text("Undocumented", None) == "undocumented"


def test_entry_texts_match_candidates(repo):
    config, cands = built(repo)
    from apropo.search import entry_texts
    assert entry_texts(load_catalog(config.output_path)["types"]) == texts(cands)


# --- CLI --------------------------------------------------------------------

def test_search_uses_vectors_and_finds_a_paraphrase(repo, fake, capsys):
    assert cli.main(["search", "--keyword", "polygon"]) == 0
    assert "nothing matches" in capsys.readouterr().out
    assert cli.main(["search", "polygon"]) == 0  # synonym of "shape" for the fake embedder
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("Shape")
    assert fake.queries == len(vectors.PROBES) + 1  # calibration probes, then the search


def test_identifier_query_skips_vectors(repo, fake, capsys):
    assert cli.main(["search", "ShapeRenderer"]) == 0
    assert fake.queries == 0


def test_unavailable_embedder_falls_back_to_keywords(repo, monkeypatch, capsys):
    class Down(FakeEmbedder):
        def embed_documents(self, texts):
            raise EmbedderUnavailable("connection refused")
    monkeypatch.setattr(cli, "make_embedder", lambda s: Down())
    assert cli.main(["search", "shape"]) == 0
    captured = capsys.readouterr()
    assert "connection refused" in captured.err and "using keyword ranking" in captured.err
    assert "Shape" in captured.out


def test_large_backlog_goes_to_the_background(repo, fake, monkeypatch, capsys):
    monkeypatch.setattr(cli, "INLINE_EMBED_MAX", 0)
    assert cli.main(["search", "shape"]) == 0
    assert fake.spawned == [repo] and fake.documents == 0
    assert "built in the background" in capsys.readouterr().err


def test_hook_starts_background_embed_only_when_behind(repo, fake, capsys):
    assert cli.main(["build", "--quiet"]) == 0
    assert fake.spawned == [repo]
    assert cli.main(["embed"]) == 0
    assert "entries embedded" in capsys.readouterr().out
    assert cli.main(["build", "--quiet"]) == 0
    assert fake.spawned == [repo]  # nothing new to embed: no second job


def test_hook_survives_a_broken_embedder(repo, monkeypatch, capsys):
    def boom(settings):
        raise RuntimeError("anything at all")
    monkeypatch.setattr(cli, "make_embedder", boom)
    assert cli.main(["build", "--quiet"]) == 0
    assert "types indexed" in capsys.readouterr().out


def test_embed_twice_embeds_nothing_the_second_time(repo, fake, capsys):
    cli.main(["embed"])
    capsys.readouterr()
    cli.main(["embed"])
    assert capsys.readouterr().out.startswith("apropo: 0 of ")


def test_stats_reports_vector_coverage(repo, fake, capsys):
    cli.main(["stats"])
    assert "Vectors: fake:bag-of-words, 0 of" in capsys.readouterr().out
    cli.main(["embed"])
    capsys.readouterr()
    cli.main(["stats"])
    out = capsys.readouterr().out
    total = out.split("Vectors: fake:bag-of-words, ")[1].split(" of ")[0]
    assert int(total) > 0


def test_background_job_is_isolated_from_the_repo(repo, monkeypatch):
    calls = []
    monkeypatch.setattr(cli.subprocess, "Popen", lambda args, **kw: calls.append((args, kw)))
    cli._spawn_embed(load_config(repo / ".apropo.toml"))
    args, kw = calls[0]
    assert args[1] == "-P" and args[2:] == ["-m", "apropo", "embed", "--quiet"]
    assert kw["cwd"] == repo and kw["start_new_session"] is True


def test_background_log_does_not_follow_a_planted_symlink(repo, tmp_path_factory, monkeypatch):
    monkeypatch.setattr(cli.subprocess, "Popen", lambda *a, **k: None)
    target = tmp_path_factory.mktemp("elsewhere") / "victim"
    target.write_text("keep me")
    cache = repo / ".apropo" / "cache"
    cache.mkdir(parents=True)
    (cache / "embed.log").symlink_to(target)
    with pytest.raises(OSError):
        cli._spawn_embed(load_config(repo / ".apropo.toml"))
    assert target.read_text() == "keep me"


# --- Ollama, against a stub server --------------------------------------------

class _Stub(http.server.BaseHTTPRequestHandler):
    requests: list = []
    status = 200

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        _Stub.requests.append((self.path, body))
        if _Stub.status != 200:
            self.send_response(_Stub.status)
            self.end_headers()
            self.wfile.write(b'{"error":"model not found"}')
            return
        # Vector encodes the text's length, so the test can check the order survives sorting.
        vectors = [[float(len(t)), 1.0] for t in body["input"]]
        data = json.dumps({"embeddings": vectors}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture
def ollama():
    _Stub.requests, _Stub.status = [], 200
    server = http.server.HTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_ollama_request_shape_order_and_normalization(ollama):
    e = OllamaEmbedder(ollama + "/", "jina/jina-embeddings-v2-base-en")
    texts = ["a much longer text", "x", "mid size"]
    out = e.embed_documents(texts)
    path, body = _Stub.requests[0]
    assert path == "/api/embed" and body["model"] == "jina/jina-embeddings-v2-base-en"
    assert body["truncate"] is True and body["input"] == sorted(texts, key=len)
    expected = np.array([[len(t), 1.0] for t in texts])
    assert np.allclose(out, expected / np.linalg.norm(expected, axis=1, keepdims=True))
    assert e.id == "ollama:jina/jina-embeddings-v2-base-en"


def test_ollama_model_prefixes():
    e = OllamaEmbedder("http://x", "nomic-embed-text")
    assert (e._query_prefix, e._doc_prefix) == ("search_query: ", "search_document: ")


def test_ollama_errors_are_unavailable(ollama):
    _Stub.status = 404
    with pytest.raises(EmbedderUnavailable, match="HTTP 404"):
        OllamaEmbedder(ollama, "missing-model").embed_query("x")
    with pytest.raises(EmbedderUnavailable):
        OllamaEmbedder("http://127.0.0.1:9", "m").embed_query("x")  # nothing listens on 9


def test_local_embedder_without_fastembed_says_how_to_install(monkeypatch):
    monkeypatch.setitem(sys.modules, "fastembed", None)
    with pytest.raises(EmbedderUnavailable, match=r"apropo\[local\]"):
        LocalEmbedder("jinaai/jina-embeddings-v2-small-en").embed_query("x")
