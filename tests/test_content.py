"""Content lint for every tracked markdown file in the repo.

Later skills and agents must pass these checks unchanged.
"""
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"


def _tracked_markdown():
    """Every *.md git tracks; untracked scratch files are never linted."""
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--", "*.md"],
                         capture_output=True, check=True).stdout.decode("utf-8")
    return sorted(ROOT / p for p in out.split("\0") if p)


MD_FILES = _tracked_markdown()
SKILL_FILES = sorted(PLUGINS.glob("*/skills/*/SKILL.md"))

# Documented, public locations of the handoff plugin itself. They never match
# MACHINE_PATHS, but are stripped first so a future pattern cannot catch them.
PUBLIC_PATHS = re.compile(r"~/\.claude/(handoffs/|handoff\.json)")
MACHINE_PATHS = re.compile(
    r"/Users/|~/dev\b|~/code\b|~/\.claude/(rules|docs|hooks|agents|scripts)\b"
)
# A hosted MCP endpoint: any http(s) URL whose path ends in /mcp or /mcp/. A period right
# after it counts as the end only when a space, closing mark or end of text follows (so
# "/mcp." ending a sentence matches and "/mcp.json" does not).
HOSTED_MCP = re.compile(
    r"https?://[^\s<>()\[\]\"'`]+/mcp/?(?![\w/-]|\.[^\s<>()\[\]\"'`])", re.IGNORECASE
)
EM_DASH = "\u2014"
AGENT_NAMES = ("scope-planner", "architect", "builder", "qa-reviewer", "shipper")
BARE_AGENT_TICKS = re.compile(r"`(?:%s)`" % "|".join(AGENT_NAMES))
BUILTIN_AGENTS = ("general-purpose", "Explore", "Plan", "claude-code-guide", "statusline-setup")
# Assignment form only: subagent_type: x, subagent_type=x, "subagent_type": "x".
BARE_SUBAGENT_TYPE = re.compile(
    r"""subagent_type[`"']?\s*[:=]\s*[`"']?(?!(?:%s)\b)(?![\w-]+:)[\w-]+"""
    % "|".join(re.escape(n) for n in BUILTIN_AGENTS)
)
SENTENCE_END = (".", "!", "?", ":")
LIST_MARKER = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")


def _conditional(line):
    low = line.lower()
    return "if installed" in low or "if available" in low


def _ids(paths):
    return [str(p.relative_to(ROOT)) for p in paths]


def _prose_lines(text):
    """Yield (number, line) for prose lines, skipping frontmatter, fences, tables, headings."""
    lines = text.split("\n")
    start = 0
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                start = i + 1
                break
    fenced = False
    for n in range(start, len(lines)):
        line = lines[n]
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if fenced:
            continue
        yield n, line


def _is_prose(line):
    s = line.strip()
    return bool(s) and not s.startswith(("#", "|", ">"))


def test_markdown_files_exist():
    assert any(p.is_relative_to(PLUGINS) for p in MD_FILES), "no markdown files found under plugins/"
    assert ROOT / "README.md" in MD_FILES


@pytest.mark.parametrize("path", MD_FILES, ids=_ids(MD_FILES))
def test_no_machine_paths(path):
    text = PUBLIC_PATHS.sub("", path.read_text(encoding="utf-8"))
    hits = [m.group(0) for m in MACHINE_PATHS.finditer(text)]
    assert not hits, f"machine-specific paths in {path}: {hits}"


@pytest.mark.parametrize("path", MD_FILES, ids=_ids(MD_FILES))
def test_no_hosted_mcp_endpoints(path):
    hits = [m.group(0) for m in HOSTED_MCP.finditer(path.read_text(encoding="utf-8"))]
    assert not hits, f"hosted MCP endpoint in {path}: {hits}"


def _em_dash_lines(text):
    """Line numbers holding an em-dash, fenced blocks included."""
    return [n + 1 for n, line in enumerate(text.split("\n")) if EM_DASH in line]


@pytest.mark.parametrize("path", MD_FILES, ids=_ids(MD_FILES))
def test_no_em_dashes(path):
    found = _em_dash_lines(path.read_text(encoding="utf-8"))
    assert not found, f"em-dash in {path} on lines {found}"


@pytest.mark.parametrize("path", MD_FILES, ids=_ids(MD_FILES))
def test_superpowers_references_are_conditional(path):
    bad = [
        f"{n + 1}: {line.strip()}"
        for n, line in enumerate(path.read_text(encoding="utf-8").split("\n"))
        if "superpowers:" in line and not _conditional(line)
    ]
    assert not bad, f"unconditional superpowers reference in {path}: {bad}"


@pytest.mark.parametrize("path", MD_FILES, ids=_ids(MD_FILES))
def test_agent_references_are_namespaced(path):
    text = path.read_text(encoding="utf-8")
    bad = [m.group(0) for m in BARE_AGENT_TICKS.finditer(text)]
    bad += [m.group(0) for m in BARE_SUBAGENT_TYPE.finditer(text)]
    assert not bad, f"bare agent names in {path} (use plugin:agent): {bad}"


def _hard_wrapped(text):
    rows = list(_prose_lines(text))
    found = []
    for (n, line), (m, nxt) in zip(rows, rows[1:]):
        if m != n + 1 or not _is_prose(line) or not _is_prose(nxt):
            continue
        body = LIST_MARKER.sub("", line).rstrip()
        if line.endswith("  ") or not body:
            continue  # markdown hard break, or a bare marker
        tail = body.rstrip(")\"'*_")
        if tail.endswith(SENTENCE_END):
            continue
        if re.match(r"^\s*[a-z]", nxt):
            found.append(f"{n + 1}: {line.strip()[:60]}")
    return found


@pytest.mark.parametrize("path", MD_FILES, ids=_ids(MD_FILES))
def test_no_hard_wrapped_paragraphs(path):
    found = _hard_wrapped(path.read_text(encoding="utf-8"))
    assert not found, f"hard-wrapped prose in {path}: {found}"


def _frontmatter(text):
    """Parse top-level keys; a block scalar (> or |) joins its indented lines."""
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return None
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return None
    keys, current = {}, None
    for line in lines[1:end]:
        m = re.match(r"^([A-Za-z_-]+):\s*(.*)$", line)
        if m:
            current = m.group(1)
            value = m.group(2).strip()
            keys[current] = "" if value in (">", ">-", ">+", "|", "|-", "|+") else value
        elif current and line.startswith((" ", "\t")):
            keys[current] = (keys[current] + " " + line.strip()).strip()
    return keys


@pytest.mark.parametrize("path", SKILL_FILES, ids=_ids(SKILL_FILES))
def test_skill_frontmatter_has_name_and_description(path):
    keys = _frontmatter(path.read_text(encoding="utf-8"))
    assert keys is not None, f"{path} has no closed frontmatter"
    assert keys.get("name") == path.parent.name, f"name must match directory in {path}"
    assert len(keys.get("description", "")) >= 20, f"description missing or too short in {path}"


def test_handoff_skill_exists():
    assert (PLUGINS / "handoff" / "skills" / "handoff" / "SKILL.md").is_file()


# Self-tests of the lint rules, so they cannot silently pass everything.
def test_lint_catches_hard_wrap():
    assert _hard_wrapped("A sentence that stops\nmid way here.\n")
    assert not _hard_wrapped("A full sentence.\nnext line\n")
    assert not _hard_wrapped("```\ncode that stops\nmid way\n```\n")
    assert not _hard_wrapped("---\nname: x\ndescription: one\nmore: two\n---\nBody.\n")


def test_lint_catches_bare_agents():
    assert BARE_AGENT_TICKS.search("use `builder` now")
    assert not BARE_AGENT_TICKS.search("use `model-routing:builder` now")
    assert not BARE_AGENT_TICKS.search("the builder wrote it")
    assert BARE_SUBAGENT_TYPE.search('subagent_type: "builder"')
    assert not BARE_SUBAGENT_TYPE.search('subagent_type: "model-routing:builder"')


def test_subagent_type_requires_assignment_and_allows_builtins():
    assert not BARE_SUBAGENT_TYPE.search("the `subagent_type` parameter picks one")
    assert not BARE_SUBAGENT_TYPE.search("`subagent_type` is `model-routing:builder`")
    assert BARE_SUBAGENT_TYPE.search("subagent_type=builder")
    assert BARE_SUBAGENT_TYPE.search('"subagent_type": "qa-reviewer"')
    assert BARE_SUBAGENT_TYPE.search("subagent_type: shipper")
    for name in BUILTIN_AGENTS:
        assert not BARE_SUBAGENT_TYPE.search(f'subagent_type: "{name}"')


def test_frontmatter_accepts_block_scalars():
    folded = "---\nname: x\ndescription: >-\n  Use when a thing\n  happens twice.\n---\nBody\n"
    assert "Use when a thing happens twice." in _frontmatter(folded)["description"]
    literal = "---\nname: x\ndescription: |\n  Use when a thing.\n---\n"
    assert _frontmatter(literal)["description"].startswith("Use when")
    assert _frontmatter("---\nname: x\ndescription: >-\n---\n")["description"] == ""
    assert _frontmatter("no frontmatter") is None


def test_superpowers_condition_is_case_insensitive():
    assert _conditional("Use superpowers:debugging. If installed, run it")
    assert _conditional("run superpowers:x IF AVAILABLE")
    assert not _conditional("run superpowers:x always")


def test_machine_paths_flag_known_bad():
    for bad in ("~/.claude/rules/x", "~/dev/x", "~/code/x", "/Users/x/y", "~/.claude/docs/a"):
        assert MACHINE_PATHS.search(bad), bad
    for ok in ("~/.claude/handoffs/a.md", "~/.claude/handoff.json", "~/.claude/CLAUDE.md"):
        assert not MACHINE_PATHS.search(PUBLIC_PATHS.sub("", ok)), ok


def test_hosted_mcp_flags_known_bad():
    for bad in ("https://example.com/mcp", "see https://mcp.example.com/mcp/ here",
                "(http://a.example.com/x/mcp)", "`https://example.com/MCP`",
               "Point it at https://mcp.example.com/mcp."):
        assert HOSTED_MCP.search(bad), bad
    for ok in ("runs locally over stdio", "https://example.com/mcp-docs",
               "https://example.com/mcp/tools", "https://github.com/example/humanizer-mcp",
               "https://example.com/mcp.json", "see https://example.com/mcp.json."):
        assert not HOSTED_MCP.search(ok), ok


def test_em_dash_rule_scans_fenced_blocks():
    assert _em_dash_lines("prose \u2014 here\n") == [1]
    assert _em_dash_lines("ok\n```\n- a \u2014 b\n```\n") == [3]
    assert not _em_dash_lines("a - b, and a: b\n")
