"""``codemap mcp``: a stdio MCP server with one tool, ``search``.

Why it exists: a plugin's subagent can't have Bash narrowed to one command
(``tools`` takes plain tool names, and plugin agents ignore per-agent hooks
and permission modes). An MCP tool *can* be named on its own in ``tools``, so
the reuse-scout agent gets exactly this search and nothing that runs commands.
It also stays alive for the session, so the embedder (and a local model) loads
once rather than on every search.

The plugin starts it in every session, including repos without codemap, so it
imports nothing heavy until a search arrives. Transport: newline-delimited
JSON-RPC 2.0 on stdin/stdout; stdout carries protocol messages only.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from codemap import __version__

SEARCH_TOOL = {
    "name": "search",
    "description": (
        "Search this repo's code map for existing types and methods that already do what you are "
        "about to write. Describe the behavior in plain words (\"format a date range for display\"); "
        "a lone identifier (\"DateRangeFormatter\") looks up that name. Returns path:line, name and "
        "one-line summary per hit; [weak match] marks results that are probably unrelated."
    ),
    "inputSchema": {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What the code does, or an identifier."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
            "keyword": {"type": "boolean", "default": False,
                        "description": "Keyword ranking only, even if vector search is on."},
        },
        "required": ["query"],
    },
}
INSTRUCTIONS = (
    "codemap catalogs this repo's public types and methods with one-line summaries. Before creating "
    "a new class, module or public method, search it for code that already does the job."
)


def _project_dir() -> Path:
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())


def call_search(arguments: dict) -> tuple[str, bool]:
    """Run one search; return (text, is_error). Never raises."""
    from codemap import cli
    from codemap.config import ConfigError, find_config, load_config

    query = arguments.get("query")
    if not isinstance(query, str) or not query.split():
        return "query must be a non-empty string", True
    limit = arguments.get("limit", 10)
    limit = min(max(int(limit), 1), 50) if isinstance(limit, (int, float)) else 10
    config_path = find_config(_project_dir())
    if config_path is None:
        return "codemap is not set up in this repo (no .codemap.toml here or above).", True
    try:
        config = load_config(config_path)
        notes: list[str] = []
        text = cli.run_search(config, query.split(), limit,
                              keyword_only=bool(arguments.get("keyword")), notes=notes)
    except ConfigError as e:
        return f"codemap: {e}", True
    except Exception as e:  # a bug must not take the session's tool down with it
        return f"codemap search failed: {type(e).__name__}: {e}", True
    if text is None:
        return "codemap: no usable map; run `codemap build`. " + " ".join(notes), True
    if notes:
        text = "\n".join(f"(note: {n})" for n in notes) + "\n" + text
    return text, False


def handle(message: dict) -> dict | None:
    """One JSON-RPC message in, the response out (None for notifications)."""
    method = message.get("method")
    msg_id = message.get("id")
    if msg_id is None:  # a notification, e.g. notifications/initialized
        return None

    def ok(result):
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def error(code, text):
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": text}}

    params = message.get("params") or {}
    if method == "initialize":
        return ok({
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "codemap", "version": __version__},
            "instructions": INSTRUCTIONS,
        })
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": [SEARCH_TOOL]})
    if method == "tools/call":
        if params.get("name") != "search":
            return error(-32602, f"unknown tool {params.get('name')!r}")
        text, is_error = call_search(params.get("arguments") or {})
        return ok({"content": [{"type": "text", "text": text}], "isError": is_error})
    return error(-32601, f"method not found: {method}")


def serve(stdin=sys.stdin, stdout=sys.stdout) -> int:
    from codemap import cli
    cli.REUSE_EMBEDDERS = True
    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("not an object")
        except ValueError:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        else:
            response = handle(message)
        if response is not None:
            stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
