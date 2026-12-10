This repo has a code map: a catalog of its public types and methods, each with a one-line summary.

Before creating a new class, interface, module, or public method, look for existing code that already does the same or nearly the same job:
- Use the codemap `search` tool, or run `codemap search <what the code does, in plain words>`, e.g. `codemap search format a date range for display`. Describe the behavior rather than guessing a name: the search matches meaning. A lone identifier (`codemap search DateRangeFormatter`) looks up that name. Results marked [weak match] are probably unrelated.
- For a broader look before planning a feature, use the reuse-scout agent: give it a description of what you are about to build.

If something fits most of the need, extend or reuse it. If you create something new anyway, say in the plan which candidates you considered and why they didn't fit. Things that only look alike can stay separate; don't force a shared abstraction.
