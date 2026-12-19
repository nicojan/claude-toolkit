# Repo rules for agents

- Never push to `main`. Work on a branch and open a PR; the maintainer squash-merges by hand. On the maintainer's machine, the `.release-gate` marker makes a local Claude Code guard refuse pushes to `main`; nothing in this repo enforces that elsewhere.
- Never add a `Claude-Session:` trailer or session links to commits or PR descriptions in this repo.
- On the maintainer's machine, `tools/githooks` runs the privacy gate and gitleaks on every commit and push; in a fresh clone there, run `git config core.hooksPath tools/githooks` first. The hooks need the private denylist and `gitleaks`, and fail closed without either. Never bypass them: `--no-verify` is forbidden. If they block a commit, fix the content.
- `.claude/` is never committed.
- Test a plugin locally with `claude --plugin-dir plugins/<name>`.
- Markdown is never hard-wrapped: one unbroken line per paragraph, list item and table row.
