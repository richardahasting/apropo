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
   branch. Comments only: **no code changes** in this branch, not even "obvious" fixes. Note
   anything you find for a separate issue.
2. Build the map and list the targets. To keep `.codemap/` out of the repo, use a scratch
   directory holding symlinks to the repo's source roots plus a `.codemap.toml` (see codemap's
   CLAUDE.md), and run from there:

   ```bash
   codemap build --quiet
   codemap stats                                    # before: note the module's coverage
   python3 <this skill's dir>/targets.py --counts   # modules, most missing first
   python3 <this skill's dir>/targets.py --module <module>      # one module's targets
   python3 <this skill's dir>/targets.py --path <file>          # one file's targets
   ```

   Targets come from `.codemap/codemap.json`, where a missing summary is `"summary": null`, on a
   type or on one of its `members`. Each line is `path:line kind name`; the line points at the
   declaration's **name**, not at where its comment goes.
3. Pick **one module** per batch (about 40 entries at most; split a large one by file). Types come
   first: the coverage target counts types. Then the members of those types, since `search` ranks
   members too.

## 1. Write each comment

For each target, **read the declaration and enough of its body and its callers** to say what it is
for. Then write the comment.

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
- **If you can't tell what it does** after reading it and its callers, don't guess: leave it and
  list it in the PR description under "Not documented: unclear purpose".

Match the file's existing comment style (tense, voice, issue references, line width).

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
   - `git diff` shows only comment lines (`git diff --stat`, then read the diff).
   - TypeScript: `npx tsc --noEmit` (with the project's tsconfig). Java: compile; if the project
     runs `-Xdoclint`, that catches malformed Javadoc (stray `</p>`, a bare `&`, `{@link}` to
     something that doesn't exist).
2. The map picked them up: `codemap build --quiet && codemap stats` from the scratch directory, and
   `targets.py --module <module>` again. Every comment you wrote should be gone from the list. One
   still listed means the comment isn't where codemap looks (see "Where the comment goes").
3. Read the module's `.codemap/<module>.md` top to bottom, as the next assistant will. Each summary
   should make sense on its own line; fix any that don't.

## 3. Hand it over

Commit the batch (comments only; list the files you add, never `git add .`) and open a PR for human
review. In the description give:

- the module and the coverage before and after (from `codemap stats`);
- entries left undocumented, and why;
- anything that looked wrong in the code while you read it (as notes for separate issues, not fixes).

The human review is the gate: a reviewer who knows the code catches the summary that is plausible and
wrong. Keep batches small enough to review in one sitting.
