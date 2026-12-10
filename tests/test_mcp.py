import io
import json
import shutil
from pathlib import Path

import pytest

from codemap import cli
from codemap.mcp import call_search, handle, serve

FIXTURES = Path(__file__).parent / "fixtures" / "java" / "src"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    shutil.copytree(FIXTURES, tmp_path / "src")
    (tmp_path / ".codemap.toml").write_text(
        '[project]\nname = "demo"\n\n[[source]]\npath = "src"\nlanguage = "java"\n'
    )
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setattr(cli, "REUSE_EMBEDDERS", False)
    return tmp_path


def request(method, params=None, msg_id=1):
    return {"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}}


def test_initialize_echoes_protocol_and_offers_tools():
    r = handle(request("initialize", {"protocolVersion": "2025-03-26"}))["result"]
    assert r["protocolVersion"] == "2025-03-26"
    assert r["capabilities"] == {"tools": {"listChanged": False}}
    assert r["serverInfo"]["name"] == "codemap"


def test_tools_list_has_only_search():
    tools = handle(request("tools/list"))["result"]["tools"]
    assert [t["name"] for t in tools] == ["search"]
    assert tools[0]["inputSchema"]["required"] == ["query"]


def test_notifications_get_no_reply_and_unknown_methods_an_error():
    assert handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert handle(request("resources/list"))["error"]["code"] == -32601
    assert handle(request("tools/call", {"name": "rm", "arguments": {}}))["error"]["code"] == -32602


def test_search_tool_returns_hits(repo):
    r = handle(request("tools/call", {"name": "search", "arguments": {"query": "shape area"}}))["result"]
    assert r["isError"] is False
    assert "src/com/example/shapes/" in r["content"][0]["text"]


def test_search_tool_without_config_is_a_tool_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    text, is_error = call_search({"query": "anything"})
    assert is_error and "no .codemap.toml" in text


@pytest.mark.parametrize("arguments", [{}, {"query": ""}, {"query": 5}])
def test_search_tool_rejects_a_bad_query(repo, arguments):
    text, is_error = call_search(arguments)
    assert is_error and "query" in text


def test_fallback_notes_reach_the_caller(repo, monkeypatch):
    from codemap.embed import EmbedderUnavailable

    class Down:
        id = "down"

        def embed_query(self, text):
            raise EmbedderUnavailable("connection refused")

        embed_documents = embed_query

    monkeypatch.setattr(cli, "make_embedder", lambda s: Down())
    text, is_error = call_search({"query": "shape"})
    assert not is_error
    assert text.startswith("(note: vector search unavailable (connection refused)")


def test_a_crash_inside_search_is_reported_not_raised(repo, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("kaput")
    monkeypatch.setattr(cli, "run_search", boom)
    text, is_error = call_search({"query": "shape"})
    assert is_error and "RuntimeError: kaput" in text


def test_serve_speaks_newline_delimited_json(repo):
    lines = [
        json.dumps(request("initialize", {"protocolVersion": "2025-06-18"}, 1)),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "",
        "{not json",
        json.dumps(request("tools/call", {"name": "search", "arguments": {"query": "Shape"}}, 2)),
    ]
    out = io.StringIO()
    assert serve(io.StringIO("\n".join(lines) + "\n"), out) == 0
    replies = [json.loads(line) for line in out.getvalue().splitlines()]
    assert [r["id"] for r in replies] == [1, None, 2]
    assert replies[1]["error"]["code"] == -32700
    assert "Shape" in replies[2]["result"]["content"][0]["text"]


def test_plugin_files_agree_with_the_server():
    plugin = Path(__file__).parent.parent / "plugin"
    mcp = json.loads((plugin / ".mcp.json").read_text())["mcpServers"]
    name = json.loads((plugin / ".claude-plugin/plugin.json").read_text())["name"]
    agent = (plugin / "agents/reuse-scout.md").read_text()
    # Claude Code names plugin MCP tools mcp__plugin_<plugin>_<server>__<tool>.
    assert f"mcp__plugin_{name}_{next(iter(mcp))}__search" in agent
    assert mcp["codemap"]["args"] == ["mcp"]
