---
name: handoff
description: Use when work is paused mid-stream ("save state", "I'm stopping here", "pick this up tomorrow") or a session is about to end or be compacted. Records the next concrete action, what is done but unverified, and what was decided or ruled out, so the next session starts working instead of re-orienting. Also writes the prompt that starts that session. Not for work that is finished and shipped.
model: sonnet
effort: medium
---

# Handoff

Write a handoff file so the next session can start **working** instead of re-orienting. In order:

1. **Update the documentation** the work touched (below).
2. **Write the handoff** (the three fields, below).
3. **Give the next-session prompt** when the task is not finished and needs another session (below).

Triggers: "write a handoff", "save state", "I'm stopping here", "pick this up tomorrow", "before we lose context". Also use it unprompted when a long session is clearly winding down with work still in flight.

## Scope: what this is NOT

A handoff is not a log of what happened. If you keep a session log or notes tool, do not restate it: a recap of accomplishments is duplicated effort and rots next to a better-maintained file. A handoff captures where the work *is*, not where it *has been*.

## Step 1: update the documentation

Before writing the handoff, bring the durable documentation in line with what this session actually changed, so the handoff can point at it instead of carrying it. Only what the work touched, and only facts that are now true:

- **Plans and specs being executed:** tick finished tasks, mark the current one, and note any deviation from the plan with its reason, in the plan file itself.
- **Project docs** for behaviour that changed: README, `docs/`, usage or setup notes, a changelog if the project keeps one.
- **The project's `CLAUDE.md`** only for a new directive or a pointer the next session must not miss.

Do not document unverified behaviour as fact: it goes in the handoff's Unverified field. Commit documentation changes with the work they describe (`docs:` type when on their own), staging named paths. If nothing durable changed, skip this step and say so in one line.

## Step 2: the three fields

Write exactly these. If a field is genuinely empty, write `None` and do not pad it.

### 1. Next action

The single concrete next step, specific enough to execute without re-deriving it. A command, a file and what to change in it, or a question to ask the user.

- Good: "Run `pytest tests/test_sweep.py -k reverse`: it was failing on the reversible-direction case before I paused."
- Useless: "Continue working on the sweep module."

If the next action is blocked, say what it's blocked on and who can unblock it.

### 2. Unverified

Everything done but **not checked**. This is the field that matters most, because it is the one most likely to be misremembered as finished.

For each item, state what would verify it. Be honest: a claim you made in conversation but never ran is unverified, regardless of how confident it sounded at the time. If you wrote code and never executed it, it goes here.

Anything actually verified belongs in one line with its evidence (the command and its result), not in a list.

### 3. Decided / ruled out

Decisions made this session **and their reasons**, plus approaches explicitly rejected. This is what compaction destroys and what causes the next session to re-litigate settled questions.

Include constraints and preferences the user stated that aren't already written down in their own `CLAUDE.md`, rules or memory. If a preference turns out to be durable rather than specific to this task, also save it, and ask which scope it is true in before defaulting to project-level memory:

- **True in every project, and expensive to miss** (the operation reports success and nothing the task produces reveals the difference): the user's global `CLAUDE.md`, as a one-line directive.
- **True of any codebase, but only while writing or reviewing:** a review checklist in the reviewer agent's definition, or a path-scoped rule, so it loads only when that work happens (a rule file with no path scope loads every session).
- **True of this project:** the project's `CLAUDE.md` or the project memory.

Defaulting everything to project memory is how a machine-wide fact ends up invisible to every other project.

## Where it goes

- **Recommended, inside a git repo:** `<repo root>/.claude/HANDOFF.md`, with `.claude/HANDOFF.md` (that file only, not all of `.claude/`, which many repos commit for settings) in `.gitignore`. It holds working state, not shared documentation. Keep it untracked on purpose: in a cloned repo a committed handoff could be someone else's text presented as your own next action, so the session-start reader surfaces the repo file only when git confirms it is untracked, `.claude` is not a submodule, and neither `.claude` nor the file is a symlink. A `trusted_roots` entry in `~/.claude/handoff.json` skips only the tracked-by-git and submodule (gitlink) checks. A symlinked or oddly cased file, and a `.claude` that is its own git checkout, are always refused. The repo file is keyed on the repo root, found by walking up from the working directory, so any subdirectory of the repo finds it.
- **Otherwise** (not in a repo, or you would rather not touch the repo): `~/.claude/handoffs/<slug>.md`. This file is keyed on the working directory's slug, not the repo root: the slug is that path, after any `path_aliases` prefix rewrite from `~/.claude/handoff.json`, with every run of characters that are not letters or digits (in any script) replaced by `-`, trimmed of leading and trailing dashes, and lowercased. `/home/ana/Work/site` becomes `home-ana-work-site`, and `/Users/ana/项目` becomes `users-ana-项目`.
- **Another machine's copy:** if you configured an extra location in `~/.claude/handoff.json` (`extra_dirs`), the reader also surfaces a newer copy of `<name>.md` from there at session start, where the name is the repo's folder name (a folder starting with `.` gets a `dot-` prefix, so `.config` is `dot-config`) or the slug above.

**READ IT BEFORE YOU WRITE IT.** One file covers a whole directory, and a directory routinely hosts more than one unfinished thread. Replacing the file wholesale is how an unrelated live thread dies silently: a session that finishes one task overwrites a handoff carrying an unresolved decision from another, including the user's explicit instruction to hold off on a proposed fix, and none of it is recoverable from disk. A session log does not cover for this, because it records what happened and carries no next action, unverified list or rejected approach.

So:

1. **Read the existing file first.** If there is none, write yours and stop.
2. **Replace your own thread's three fields.** That part is a snapshot of now.
3. **Carry forward every thread you did not touch**, under a `## Carried forward: other live threads` heading, as a compact block per thread: its next action, anything load-bearing that is unverified, and any trap or settled root cause that would otherwise be re-investigated. A few lines each: enough to act on, not the whole original.
4. **Drop a carried thread only when you can see it closed**, not when it merely looks stale. If you cannot tell, carry it and say you could not tell.
5. **A newer copy from another machine counts as the existing file.** If the session-start reader showed you one from an extra location, read it before writing and carry its threads forward under the same heading, as in step 3. Merging two machines' threads is a judgment, so do it here, in a session. Never write into the extra location yourself, since it is a read-only copy.

## Format

Keep **your own thread** under 300 words. A handoff nobody reads is worthless, and length is the main reason they go unread. One line per item, and no hard wrapping: write each paragraph and list item as a single line.

**Carried threads sit outside that budget**, at roughly five lines each. The file grows only while threads are genuinely open and shrinks as they close, so a long file is a signal about the work rather than a failure of the handoff. Never trim a carried thread to hit the word count. The reader surfaces the first 2,500 characters of the file, so put your own thread first.

```markdown
# Handoff: <task in one line>
_<ISO timestamp> · <branch or cwd>_

## Next action
<the one concrete step>

## Unverified
- <thing done>; verify with: <command or check>

## Decided / ruled out
- <decision>, because <reason>
- Rejected: <approach>, because <reason>

---

## Carried forward: other live threads
### <thread>: <state> (from the <timestamp> handoff)
- **Next action:** <the one step>
- **Unverified:** <the load-bearing one>; verify with: <command>
- **Trap / settled:** <what not to re-investigate, and why>
```

Omit the carried section entirely when there is nothing to carry. Do not leave it in empty.

## Step 3: the next-session prompt

**When the task is not finished and finishing it needs another session, end with the prompt that starts that session. Produce it, do not just offer it.** That covers a session about to run out of context or usage, and the user saying they will pick this up fresh ("resuming in a new session", "pick this up tomorrow"). Skip it when the work is finished, or when what remains is only for the user to do (then list those steps plainly instead). When it is unclear whether another session is needed, give it: a prompt nobody uses costs nothing.

**The division of labour, and why the path is always named.** The session-start reader surfaces the file automatically, so the prompt does **not** restate it: the file carries the STATE, the prompt carries the INSTRUCTION. But the reader finds the repo file by the repo root and the loose file by the working directory's slug, and it ignores handoffs older than 7 days. A session resumed a week later is surfaced nothing. A session resumed one directory over is surfaced something worse than nothing: a different thread's handoff, carrying exactly the same authority.

So **name the handoff's full path in the prompt every time**, even when you are certain the reader will fire. It costs one line, and it is the difference between the prompt working anywhere and the next session confidently resuming the wrong work.

Five lines, in this order. Anything a reader would skip belongs in the file instead:

```
Working in <cwd>. Resuming: <the task, one line>.
Read <full path to the handoff> first, it has the state.
Next: <the one concrete action, imperative>.
Do NOT trust yet: <the load-bearing unverified item>. Verify with <command>.
Already settled, do not reopen: <the decision most likely to be re-litigated>.
```

**The `Do NOT trust yet` line is the one that earns this feature.** A fresh session reads a confident handoff and builds on it, and the field most likely to be misremembered as finished is exactly the one the reader's own banner flags as unverified. Naming the verification command inline is what makes re-checking cheaper than assuming.

Drop any of the last three lines that is genuinely empty rather than padding it. But if Unverified had entries and you drop that line, you have made the prompt worse than no prompt. Keep it under about 120 words, and print it in a fenced block so it can be copied in one gesture.

## Escape hatch

If you cannot honestly tell which work is verified, because the session is long and the evidence is no longer in context, **say so in the file** rather than guessing. `Unverified: unclear, session compacted before I could confirm` is useful. A fabricated green checkmark is worse than nothing.
