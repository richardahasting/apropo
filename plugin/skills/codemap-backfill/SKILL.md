---
name: codemap-backfill
description: Write the missing doc comments that codemap's catalog needs, one module at a time, for human review. Use when `codemap stats` shows coverage below target, when asked to backfill, document or summarize a codebase's classes and methods for codemap, or to catch up an existing codebase before turning codemap on.
---

# codemap backfill

codemap catalogs a codebase's public types and methods by the **first sentence of each one's doc
comment**. An entry with no doc comment shows as `(no summary)`: the assistant searching the map
before writing new code can't tell what it is, so the duplication codemap exists to prevent goes
through. This skill writes those missing comments, in batches by module, as a branch a human
reviews. It is the one-time catch-up for an existing codebase. After that, `codemap check` in CI
keeps coverage up.

**The output is documentation that people and models will trust.** A wrong summary is worse than
none: it sends the next assistant to the wrong code, or past the right one. Every comment is
written from reading the code, never from the name alone.

## 0. Set up

1. Work on a branch in the target repo (`docs/codemap-backfill-<module>`), never on the default
   branch, and follow the repo's own rules for tracking the work (an issue first, a board card).
   Comments only: **no code changes** in this branch, not even "obvious" fixes. Note anything you
   find for a separate issue.
2. Build the map and list the targets. To keep `.codemap/` out of the repo, use a scratch
   directory holding symlinks to the repo's source roots plus a `.codemap.toml` (see codemap's
   CLAUDE.md), and run from there:

   ```bash
   codemap build --quiet
   codemap stats                                    # project-wide coverage
   python3 <this skill's dir>/targets.py --counts   # per module: types and members summarized (before/after)
   python3 <this skill's dir>/targets.py --module <module>      # one module's targets
   python3 <this skill's dir>/targets.py --path <file>          # one file's targets
   ```

   Targets come from `.codemap/codemap.json`, where a missing summary is `"summary": null`, on a
   type or on one of its `members`. A line `path:line kind name (no summary)` is a target; a type
   line without that mark already has a summary and is shown only as the parent of the members
   indented below it, which are targets. Lines point at the declaration's **name**, not at where its
   comment goes. `0 targets remaining` means the filter matched and nothing is left; `no types match
   the filter` means the module or path is wrong.
3. Pick **one module** per batch (about 40 entries at most). Split a large module by file, and a
   large file by type (an API client object with 100 methods is a batch of its own). Types come
   first: the coverage target counts types. Then the members of those types, since `search` ranks
   members too.
4. Line numbers go stale as soon as you insert a comment above them. Either work through a file
   **from the bottom up**, or rebuild (`codemap build --quiet`) and re-list the file between passes.

## 1. Write each comment

For each target, **read the declaration and enough of its body and its callers** to say what it is
for. Then write the comment. For a thin client wrapper (a method that only calls a REST endpoint),
read the server handler it calls too: that is where the permission rules and edge cases live, and
"what it does" means what the server does.

**The first sentence is the summary.** codemap cuts it at the first period followed by whitespace,
or at the first `@tag`, and strips HTML, `{@link X}` and `{@code X}` to plain text. So:

- **It stands alone.** It is read in a one-line list, next to the name, with nothing around it.
- **Say what it does or is, in the domain's words**, and add the words someone would search for when
  about to rewrite it: "Moves a card to another list, completing it if the list is terminal." not
  "Handles card moves." Prefer the verb a caller would use ("Archives", "Formats", "Fetches").
- **Don't restate the name** ("CardService is the service for cards.") or the signature's types.
- **Start with a verb for functions and methods** ("Returns…", "Creates…", "Checks whether…"), and
  a noun phrase for types ("A card's checklist item, with who ticked it and when.").
- **No period inside the first sentence** except at its end: write "for example", not "e.g." in the
  middle, and avoid version numbers and file names with dots there. (codemap skips a few
  abbreviations, but don't rely on it.)
- **One sentence, usually under ~20 words.** Detail goes in the following sentences or paragraphs,
  which the catalog doesn't show but readers of the code will.
- Name the issue number when the code's own comments do (`(#704)`), as the codebase's style does.
- **Nothing before the summary.** A comment that opens with a tag (`/** @deprecated use x */`)
  has an empty summary and stays a target: put a sentence first, then the tag.
- **If you can't tell what it does** after reading it and its callers, don't guess: leave it and
  list it in the PR description under "Not documented: unclear purpose".

Match the file's existing comment style (tense, voice, issue references, line width).

### Comments that are already there

Fixing an existing comment is in scope when it stops an entry from getting the right summary, and
it is still a comment-only change:

- a doc comment sitting on the wrong declaration (two stacked above one item, the other bare): move
  it to its own declaration;
- a file-level comment placed directly above the first declaration, so it becomes that item's
  summary: separate it with a blank line and a `//` or non-doc `/* */` comment, or move it to the
  top of the file, and give the item its own;
- a comment that opens with a tag, or that is now false (the code changed under it): add or correct
  the first sentence.

A summary that is merely weak or vague but not wrong is out of scope for the batch: list it in the
PR description, so the batch stays reviewable.

### Where the comment goes

Only a doc comment that **immediately precedes** the declaration counts; nothing may sit between them
but annotations or decorators.

- **Java:** a `/** … */` block above the declaration, above its annotations. `//` and `/* */`
  comments don't count.
- **TypeScript / JavaScript:** a `/** … */` block. For an exported declaration it goes **above the
  `export` keyword** (`/** … */ export function …`, `/** … */ export const api = {`), and above any
  decorators. For a member of an exported object literal (an API client such as
  `cardApi = { get: … }`), above the property. For a class member, above the member.
- **Python** (when supported): the docstring as the first statement of the body.

Don't document what codemap deliberately leaves out: private members, undocumented constructors,
plain getters and setters. Documenting them is fine when there's something to say; it just isn't
the goal.

## 2. Check each batch

1. The code still builds, and the comments didn't change it:
   - Only comment lines changed. This prints any changed line that isn't one (it should print
     nothing): `git diff -U0 | grep -E '^[-+]' | grep -vE '^(\+\+\+|---)' | grep -vE '^[-+]\s*(/\*\*|/\*|\*|\*/|//)'`
     (for Python, check docstring lines by eye). Then read the diff.
   - TypeScript: `npx tsc --noEmit` (with the project's tsconfig). Java: compile; if the project
     runs `-Xdoclint`, that catches malformed Javadoc (stray `</p>`, a bare `&`, `{@link}` to
     something that doesn't exist).
2. The map picked them up: `codemap build --quiet`, then `targets.py --module <module>` again
   (`0 targets remaining` when done) and `targets.py --counts --module <module>` for the figures.
   One still listed means the comment isn't where codemap looks (see "Where the comment goes") or
   opens with a tag.
3. Read the module's `.codemap/<module>.md` top to bottom, as the next assistant will. Each summary
   should make sense on its own line; fix any that don't.

## 3. Hand it over

Commit the batch (comments only; list the files you add, never `git add .`) and open a PR for human
review. In the description give:

- the module and its coverage before and after, types and members (from `targets.py --counts`);
- entries left undocumented, and why;
- anything that looked wrong in the code while you read it (as notes for separate issues, not fixes).

The human review is the gate: a reviewer who knows the code catches the summary that is plausible and
wrong. Keep batches small enough to review in one sitting.
