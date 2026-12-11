#!/usr/bin/env bash
# PreToolUse on Write: when the file being written lies in a repo whose
# .apropo.toml turns on [write_check], look for existing code before a new
# source file is written (apropo hook pre-write does the work and decides).
# Everywhere else this returns at once, without starting Python: it runs on
# every Write in every session.
# Never fails the write: every path exits 0.

command -v apropo >/dev/null 2>&1 || exit 0
payload="$(cat)"

# The repo is the file's, not the session's: a session started in the main
# checkout writes into its worktrees. A JSON string can't contain an unescaped
# quote, so "file_path" here can only be the key; a path with escapes in it is
# skipped (the pre-filter fails open only toward not checking).
file="$(printf '%s' "$payload" | sed -n 's/.*"file_path"[[:space:]]*:[[:space:]]*"\([^"\\]*\)".*/\1/p' | head -n 1)"
case "$file" in
    /*) dir="$(dirname "$file")" ;;
    *) exit 0 ;;
esac
while [ ! -f "$dir/.apropo.toml" ]; do
    [ "$dir" = "/" ] && exit 0
    dir="$(dirname "$dir")"
done
# Cheap pre-filter; apropo parses the TOML properly.
grep -q '^\[write_check\]' "$dir/.apropo.toml" 2>/dev/null || exit 0

cd "$dir" 2>/dev/null || exit 0
printf '%s' "$payload" | apropo hook pre-write 2>/dev/null
exit 0
