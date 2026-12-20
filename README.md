# claude-toolkit

Four plugins for [Claude Code](https://code.claude.com), Anthropic's coding agent. I'm Nico Jan, a UX designer and creative technologist ([nicojan.com](https://nicojan.com)), and these are tools I use daily, rewritten so they work on anyone's machine.

They share one idea: tools that remember how I work. Each Claude Code session starts without the last one's context. `handoff` remembers where a session stopped. `humanizer` remembers how I write. `model-routing` encodes how I spend effort across models, and `taking-notes` encodes how a strong student takes notes.

I built the toolkit with Claude Code. Changes reach `main` only through pull requests that must pass CI (tests, manifest validation, gitleaks, and a privacy check), and I review and merge each one by hand.

I don't accept outside pull requests: CI needs private settings that a pull request from a fork can't reach, so it can't pass. Issues are welcome, for bugs and suggestions.

## Install

You need Claude Code, `git` (`uv` uses it to fetch the pinned `humanizer` source, and the `handoff` hook uses it), `python3` for the `handoff` and `model-routing` hooks, and [`uv`](https://docs.astral.sh/uv/) for `humanizer`.

Add the marketplace once, then install the plugins you want:

```text
/plugin marketplace add nicojan/claude-toolkit
/plugin install handoff@claude-toolkit
/plugin install model-routing@claude-toolkit
/plugin install taking-notes@claude-toolkit
/plugin install humanizer@claude-toolkit
```

Each plugin stands alone, so install one or all four.

## The plugins

### handoff

Remembers where a session stopped.

When work pauses mid-task, the next session usually spends its first stretch working out what state things are in, and it often trusts a claim that was never checked. The `handoff` skill writes a short file with three fields: the next concrete action, what was done but not verified, and what was decided or ruled out and why. When the work needs another session, it also writes a five-line prompt for starting it. Say "save state" or "I'm stopping here" and Claude uses it.

At the start of every session, a hook reads the handoff for the directory you're in and shows it to Claude, with a reminder to re-check the unverified items. It only shows a handoff written in the last 7 days, and only the first 2,500 characters of it.

The reader looks in up to three places:

- `.claude/HANDOFF.md` at the root of the git repo you're in, as long as git does not track it.
- `~/.claude/handoffs/<slug>.md`, which works inside a repo or anywhere else. The slug comes from the working directory path.
- Any folder you list under `extra_dirs` in the settings below, for a newer copy written on another machine.

A committed `.claude/HANDOFF.md` is ignored on purpose. That file arrives with a clone, so in someone else's repo it could be their text, shown to Claude as your own next step. If you keep handoffs in your repos, add this line to `.gitignore`:

```text
.claude/HANDOFF.md
```

Settings are optional and live in `~/.claude/handoff.json`:

```json
{
  "trusted_roots": ["~/work"],
  "extra_dirs": ["~/Sync/handoffs"],
  "path_aliases": {"/Volumes/Work": "~/work"}
}
```

`trusted_roots` lists folders whose repos you trust to show a handoff even when git tracks it. `extra_dirs` names read-only folders holding handoff copies from another machine. `path_aliases` rewrites a path prefix before the slug is made, so the same project gets the same slug on two machines. Set `CLAUDE_HANDOFF_READER_OFF=1` to turn the reader off.

### model-routing

Encodes how I spend effort.

Running everything on the largest model at the highest effort costs the most, and most work doesn't need it. This plugin adds five agents, each pinned to a model and effort level, and a short guide that tells Claude when to hand work to them.

| Agent | Owns | Tier |
|-------|------|------|
| `model-routing:scope-planner` | Clarifying the ask, cutting scope, defining "done" | opus / high |
| `model-routing:architect` | The design or approach decision | opus / high |
| `model-routing:builder` | Producing the deliverable | sonnet / medium |
| `model-routing:qa-reviewer` | Reviewing what the builder produced, read-only | opus / high |
| `model-routing:shipper` | Commits, CI, formatting, export, packaging | sonnet / medium |

Judgment goes to the larger model, and production and delivery go to the cheaper one. For mechanical work like renames and file moves, the guide tells Claude to pass `haiku`. Small, clear tasks stay in the main conversation, because delegating a one-line change costs more than doing it.

Two skills come with it: `deep` for decisions where a wrong answer is expensive, and `verify` for getting tests, builds, and lint back to green. Typing `/model-routing:deep` runs it on opus at `xhigh` effort, and typing `/model-routing:verify` runs it on sonnet at `medium`. When Claude picks either skill on its own, it runs on the session's current model.

The opus agents and `deep` request Opus, and I haven't tested them on a plan without Opus access.

A hook adds the routing guide, under 2,000 characters, to the start of every session. In my experience Claude rarely uses the agents without it.

### taking-notes

Encodes how a strong student takes notes.

Ask for notes on a chapter, article, handout, or transcript, and Claude writes the kind a strong high-school student would write by hand: headings, lowercase fragment bullets, and common shorthand (b/c, w/, →, vs.), saved as a dated Markdown file. Every fact comes from the source, with nothing added from outside, even when the addition is correct. Students are often graded on using the assigned text, and outside facts can't be cited back to it.

It reads PDFs with `pdftotext` from poppler when that's installed, and falls back to reading the pages as images when it isn't or when the PDF is a scan.

### humanizer

Remembers how I write.

This plugin runs the open-source humanizer MCP server from [nicojan/humanizer-mcp](https://github.com/nicojan/humanizer-mcp) on your machine. It holds the rules I write by and a checker that flags the patterns that make prose read as machine-written. The server's instructions ask Claude to run a check-and-fix loop on prose it writes: draft, check, fix what's flagged, check again. Expect a few extra tool calls whenever Claude writes prose for a person to read.

The server starts locally over stdio through `uvx`, pinned to a reviewed commit of that repo. It never contacts a server of mine. New humanizer code reaches you only when a reviewed change here moves the pin. That commit pins every runtime dependency to an exact version, so the pin fixes those too. Build-time tools are not pinned. The launch line asks uv for Python 3.12, which uv downloads if you don't have it.

## What runs on your machine

Three things run automatically: two session-start hooks and one local server. Everything else is a command Claude runs when you ask for something, under Claude Code's usual permission prompts. Here is the full list:

- `handoff` runs a `python3` hook at session start that reads handoff files and prints them into the session.
- `model-routing` runs a `python3` hook at session start that prints the routing guide into the session.
- `humanizer` starts a local MCP server through `uvx` when Claude Code starts. The first launch downloads the pinned version, its dependencies, and, if uv has none, Python 3.12. With nothing cached that took about 9 seconds on an M-series Mac. On a slow connection the first launch can take longer than Claude Code's MCP startup timeout; if the server shows as failed on first start, restart Claude Code once and it comes up from the cache.
- `taking-notes` has no hooks or servers. When you ask for notes, Claude may run `pdftotext`, `mktemp`, `grep`, and similar commands to read the source.
- The `verify` skill in `model-routing` runs your project's tests, build, and lint when you ask for it.

## Updates

Claude Code leaves auto-update off for third-party marketplaces, this one included. To turn it on, run `/plugin`, open the Marketplaces tab, select `claude-toolkit`, and switch auto-update on. With it on, future changes to these plugins, including the hook code above, reach your machine and run without a prompt. Each one passes CI and my review before it merges, but that is the agreement you're making.

To stay pinned on the version you installed, leave auto-update off. Take each update yourself when you want it, in one of three ways:

- `/plugin` → Marketplaces → `claude-toolkit` → Update marketplace, which updates every plugin you installed from it.
- `/plugin` → Installed → the plugin → Update now.
- From your shell, `claude plugin update <plugin>@claude-toolkit`.

## Uninstall

Remove one plugin inside a session:

```text
/plugin uninstall handoff@claude-toolkit
```

Or from your shell, which acts on user scope unless you pass `--scope project` or `--scope local`:

```text
claude plugin uninstall handoff@claude-toolkit
```

Or remove the marketplace and everything installed from it, inside a session:

```text
/plugin marketplace remove claude-toolkit
```

Delete `~/.claude/handoff.json` and `~/.claude/handoffs/` too if you made them. If you used repo handoffs, delete each repo's `.claude/HANDOFF.md` and the `.claude/HANDOFF.md` line in its `.gitignore`.

## Security

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
