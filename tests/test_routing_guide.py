import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent / "plugins" / "model-routing"
HOOKS = PLUGIN / "hooks"
HOOK = HOOKS / "routing_guide.py"
GUIDE = HOOKS / "routing-guide.md"
AGENTS = ("scope-planner", "architect", "builder", "qa-reviewer", "shipper")
TIERS = {
    "scope-planner": ("opus", "high"),
    "architect": ("opus", "high"),
    "qa-reviewer": ("opus", "high"),
    "builder": ("sonnet", "medium"),
    "shipper": ("sonnet", "medium"),
}


def _run(script):
    return subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30
    )


def _frontmatter(path):
    parts = path.read_text(encoding="utf-8").split("---\n", 2)
    assert len(parts) == 3, f"no frontmatter in {path}"
    return dict(re.findall(r"^([A-Za-z_-]+):[ \t]*(\S.*)$", parts[1], re.MULTILINE))


def test_guide_under_2000_chars():
    assert len(GUIDE.read_text(encoding="utf-8")) < 2000


def test_guide_names_all_five_namespaced_agents():
    text = GUIDE.read_text(encoding="utf-8")
    for name in AGENTS:
        assert f"model-routing:{name}" in text, name


def test_hook_output_shape():
    result = _run(HOOK)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert set(payload) == {"hookSpecificOutput"}
    out = payload["hookSpecificOutput"]
    assert out["hookEventName"] == "SessionStart"
    assert out["additionalContext"] == GUIDE.read_text(encoding="utf-8")


def test_hook_silent_when_guide_missing(tmp_path):
    lone = tmp_path / "routing_guide.py"
    shutil.copy(HOOK, lone)
    result = _run(lone)
    assert result.returncode == 0
    assert result.stdout == ""
    assert result.stderr == ""


def test_hook_silent_when_guide_unreadable(tmp_path):
    lone = tmp_path / "routing_guide.py"
    shutil.copy(HOOK, lone)
    (tmp_path / "routing-guide.md").mkdir()  # a directory: read fails
    result = _run(lone)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_hooks_json_wires_session_start():
    config = json.loads((HOOKS / "hooks.json").read_text(encoding="utf-8"))
    command = config["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert command == 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/routing_guide.py"'


@pytest.mark.parametrize("name", AGENTS)
def test_agents_keep_model_and_effort_frontmatter(name):
    keys = _frontmatter(PLUGIN / "agents" / f"{name}.md")
    assert keys["name"] == name
    assert (keys["model"], keys["effort"]) == TIERS[name]
    assert not {"hooks", "mcpServers", "permissionMode"} & set(keys)


def test_qa_reviewer_applies_users_own_checklists():
    text = (PLUGIN / "agents" / "qa-reviewer.md").read_text(encoding="utf-8")
    assert "CLAUDE.md" in text and "checklist" in text
