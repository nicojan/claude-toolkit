# Clean-room smoke test

`clean_room.sh` proves that a stranger can install the toolkit from nothing. It runs every `claude` call with `HOME` set to a fresh temporary directory, so your real `~/.claude` and `~/.claude.json` are never read or written, and it deletes that directory when it exits.

## Run it

```
smoke/clean_room.sh --marketplace <owner>/<repo>            # from GitHub, once the repo is public
smoke/clean_room.sh --local /path/to/claude-toolkit         # dry run against a local clone
smoke/clean_room.sh --local /path/to/claude-toolkit --no-session
smoke/clean_room.sh --marketplace <owner>/<repo> --expect-no-uv
```

Each assertion prints `PASS`, `FAIL` or `SKIP` followed by its name. The exit code is non-zero if any assertion failed. A `SKIP` is not a pass: it means the check did not run, and when anything was skipped the last line says `NOT VERIFIED` and gives the skip count instead of a bare success.

| Option | Effect |
| --- | --- |
| `--marketplace SLUG` | Add the marketplace from GitHub (`owner/repo`). |
| `--local PATH` | Add the marketplace from a local directory. Use it to rehearse before the repo is public. |
| `--no-session` | Skip the assertion that needs a model session. |
| `--expect-no-uv` | Assert that `uv` is absent and that humanizer then fails to connect, instead of asserting that it connects. |
| `--home DIR` | Use `DIR` as the clean home instead of a temp dir. It is kept on exit. The real home is refused. |

## What it asserts

| Assertion | Needs a model | How |
| --- | --- | --- |
| `marketplace-add` | no | `claude plugin marketplace add <source> --json` exits zero. |
| `install <plugin>` | no | `claude plugin install <plugin>@claude-toolkit --yes` for handoff, model-routing, taking-notes and humanizer. |
| `plugin-list shows <plugin>` | no | `claude plugin list --json` contains `<plugin>@claude-toolkit`. |
| `handoff-seeded-surfaces` | no | Seeds `~/.claude/handoffs/<slug>.md` in the clean home for a temp directory, then runs the plugin's own SessionStart hook command and checks that a marker from the file appears in its output. |
| `handoff-committed-not-surfaced` | no | In a temp git repo, commits `.claude/HANDOFF.md` and expects the hook to print nothing about it. As a control it then untracks the same file and expects it to surface, so a silent hook cannot pass by being broken. |
| `humanizer-uv-present` / `humanizer-mcp-connects` | no | Checks `uv` is on `PATH`, then requires the `plugin:humanizer:` line of `claude mcp list` to end in `Connected`. A missing line is a FAIL. |
| `humanizer-uv-absent` / `humanizer-fails-without-uv` | no | With `--expect-no-uv`: `uv` must be missing, and the `plugin:humanizer:` line must be present and show `Failed`. A missing line is a FAIL. |
| `humanizer-check-call` | no | Reads the installed plugin's `.mcp.json`, starts its stdio server, sends `initialize`, `notifications/initialized`, `tools/list` and a `tools/call` of `humanizer_check_text`, and passes only if the result contains `prohibitions_clear`. Done by `smoke/mcp_check.py` with a timeout. Skipped with `--expect-no-uv`. |
| `session-handoff-surfaces` | yes | Additional to the hook check above: `claude -p` in a seeded directory, asking the model to repeat the marker it was shown at session start. The only assertion that needs credentials. |

The handoff assertions run the hook directly, with the installed plugin root and a SessionStart JSON event on stdin, and inspect stdout. That tests the shipped hook file without needing a model, so it needs no auth. `session-handoff-surfaces` repeats the check end to end through a model session.

The temp directory names, the slug rule (runs of anything that is not a letter or digit in any script become `-`, lowercased) and the trust rule for committed files come from `plugins/handoff/hooks/handoff_reader.py`.

## Environment

Only `HOME` is not enough, so the script also unsets every `GIT_*` and `UV_*` variable, `GH_TOKEN`, `GITHUB_TOKEN` and `SSH_AUTH_SOCK`, and sets `GIT_CONFIG_NOSYSTEM=1`, `GIT_TERMINAL_PROMPT=0` and `CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1`. A fresh home therefore also means an empty `uv` cache. `ANTHROPIC_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN` are removed from the environment too and handed only to the `claude -p` call.

## How humanizer's connection is read

`claude mcp list` prints one line per server, and a plugin's server is named `plugin:<plugin>:<server>`. The script judges only the line starting with `plugin:humanizer:`, so a claude.ai connector or a path that happens to contain `humanizer` or `connected` cannot count. The failure form (`- ✘ Failed to connect`) and the not-trusted form (`Not checked`) were observed; the success form (`- ✔ Connected`) was observed with the published humanizer plugin. The script marks its temp working directory as trusted in the clean home's own `~/.claude.json`, because plugin servers are not started in an untrusted folder.

## Authentication

Marketplace add, install, list, `claude mcp list` and the hook checks need no login. Only `session-handoff-surfaces` does. The clean home has no credentials, so provide them without copying your config:

- Set `ANTHROPIC_API_KEY` in the environment of the script. It passes through to `claude` unchanged.
- Or set `CLAUDE_CODE_OAUTH_TOKEN`, which you can create once with `claude setup-token`.
- Or log in once inside a home you keep: `HOME=$HOME/.toolkit-smoke claude auth login`, then run the script with `--home $HOME/.toolkit-smoke`. That directory holds only the smoke test's login. On macOS the login may be stored in the Keychain rather than under the home, in which case prefer a token.

If neither variable is set and `claude auth status` fails, the script reports `FAIL session-auth`. Pass `--no-session` to skip those assertions instead.

## Linux container

```
docker build -f smoke/Dockerfile.linux -t toolkit-smoke smoke
docker run --rm -e ANTHROPIC_API_KEY toolkit-smoke --marketplace <owner>/<repo>
```

The image is Debian with git, Python 3, Node and the Claude Code CLI, and runs as a non-root user. It installs `uv` by default. For the no-uv case build with `--build-arg WITH_UV=0` and run with `--expect-no-uv`.

## Humanizer and uv

Humanizer's MCP server is started through `uv`. Without `uv` on `PATH` the plugin installs but its server fails to connect, and `claude mcp list` shows it as failed. That is the documented failure path, and `--expect-no-uv` asserts it. On a Mac that has `uv`, run the script with a `PATH` that leaves out the directory holding `uv`, or use the container.
