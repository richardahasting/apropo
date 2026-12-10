# Security

## Reporting a vulnerability

Please report it privately, through GitHub: **Security → Report a vulnerability** on this repository
(private vulnerability reporting). Don't open a public issue. You should hear back within a week.

## What counts

apropo is built to run on code you didn't write: in CI on pull requests, and at the start of every
Claude Code session in a repo that has a `.apropo.toml`. So a repository should never be able to
make apropo do something its user didn't choose. In particular:

- **Parsing never runs the repo's code.** Sources are parsed with tree-sitter; nothing is imported,
  evaluated or built.
- **A repo can't choose where its code is sent.** The embedder (Ollama URL, model, local or none) comes
  only from the user's `~/.config/apropo/config.toml` or environment. An `[embedder]` table in a
  repo's `.apropo.toml` is an error.
- **Nothing from the repo lands on Python's import path.** The background embed runs as
  `python -P -m apropo`, so a `json.py` planted in the repo isn't imported.
- **Writes stay inside the repo's output directory.** `[output] dir` can't be absolute or contain
  `..`; a symlink anywhere on the way (a committed `.apropo` link, say) is refused; files are written
  atomically through a fresh temporary file, and logs are opened without following symlinks. The
  vector index loads with `allow_pickle=False`.

A way around any of these is a vulnerability. So is anything that lets repository contents run code,
read or write files outside the repo and apropo's own folders, or send data somewhere the user didn't
configure.

## Supported versions

apropo is pre-release. Fixes go to `main`; there are no maintained release branches yet.
