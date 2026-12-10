#!/usr/bin/env bash
# SessionStart: refresh the code map and, in a repo that uses apropo, put the
# reuse rule in front of the model. In any other repo: print nothing.
# Never fails the session: every path exits 0.

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "${CLAUDE_PROJECT_DIR:-$PWD}" 2>/dev/null || exit 0

has_config() {
    local dir="$PWD"
    while :; do
        [ -f "$dir/.apropo.toml" ] && return 0
        [ "$dir" = "/" ] && return 1
        dir="$(dirname "$dir")"
    done
}

emit() {  # $1: text for the model's context
    CONTEXT="$1" python3 -c 'import json, os; print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": os.environ["CONTEXT"]}}))' 2>/dev/null
}

if ! command -v apropo >/dev/null 2>&1; then
    has_config && emit "apropo: this repo has a .apropo.toml, but the apropo CLI is not installed, so there is no code map this session. Install it (see the apropo README) and run \`apropo setup\`."
    exit 0
fi

line="$(apropo build --quiet 2>/dev/null)"
[ -n "$line" ] || exit 0   # no .apropo.toml: apropo is off here
emit "$line

$(cat "$here/reuse-rule.md" 2>/dev/null)"
exit 0
