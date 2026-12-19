# Security

## Reporting a vulnerability

Please report it privately. The preferred way is a GitHub security advisory: open the Security tab of this repository and choose "Report a vulnerability". GitHub private vulnerability reporting is not enabled yet; it becomes available when the repository goes public. Until then, or if that button is missing, email hi@nicojan.com with the details. Please do not file a public issue for a vulnerability.

Include the plugin, what an attacker could do, and the steps to reproduce it.

## Auto-update

These plugins run code on your machine. `handoff` and `model-routing` run `python3` hooks at the start of every session, and `humanizer` starts a local MCP server through `uvx`. None of them sends your data to a server of mine.

Auto-update is off by default for this marketplace. If you turn it on, every future change to these plugins runs on your machine without a prompt. Changes reach `main` only through pull requests that must pass CI (tests, manifest validation, gitleaks and a privacy check), and the maintainer reviews and merges each one by hand. If you'd rather review changes yourself, leave auto-update off and update when you choose.

## If a bad release ships

If a change that reached `main` turns out to be harmful:

1. It is reverted on `main` through the same reviewed process as any other change.
2. A GitHub security advisory is published here, saying which commits were affected and what the bad version could have done on a machine that ran it.
3. A note goes out wherever the toolkit was announced, pointing to the advisory.

A revert stops future runs only. It cannot undo anything the bad version already did, which is why the advisory spells that out so you can check your own machine.

The revert also takes time to reach you. With auto-update on, Claude Code fetches updates after a session starts, and they load at the next start or after `/reload-plugins`, so the bad hook can still run at the next session start before the fix arrives. With auto-update off, anyone who updated to the bad version keeps it until they update or uninstall.

When an advisory names a bad version, do one of these right away:

- Update: `/plugin` → Marketplaces → `claude-toolkit` → Update marketplace, or from your shell `claude plugin update <plugin>@claude-toolkit`, then run `/reload-plugins` or restart Claude Code.
- Uninstall: `/plugin uninstall <plugin>@claude-toolkit`, or from your shell `claude plugin uninstall <plugin>@claude-toolkit`.
