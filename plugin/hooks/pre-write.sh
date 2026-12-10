#!/usr/bin/env bash
# PreToolUse on Write: in a repo whose .apropo.toml turns on [write_check],
# look for existing code before a new source file is written (apropo hook
# pre-write does the work and decides). Everywhere else this returns at once,
# without starting Python: it runs on every Write in every session.
# Never fails the write: every path exits 0.

cd "${CLAUDE_PROJECT_DIR:-$PWD}" 2>/dev/null || exit 0
command -v apropo >/dev/null 2>&1 || exit 0

dir="$PWD"
while [ ! -f "$dir/.apropo.toml" ]; do
    [ "$dir" = "/" ] && exit 0
    dir="$(dirname "$dir")"
done
# Cheap pre-filter; apropo parses the TOML properly.
grep -q '^\[write_check\]' "$dir/.apropo.toml" 2>/dev/null || exit 0

apropo hook pre-write 2>/dev/null
exit 0
