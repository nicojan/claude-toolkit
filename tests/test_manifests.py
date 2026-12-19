import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARKETPLACE = ROOT / ".claude-plugin" / "marketplace.json"
PLUGINS = ROOT / "plugins"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _plugin_dirs():
    return sorted(p for p in PLUGINS.iterdir() if p.is_dir()) if PLUGINS.is_dir() else []


def _entries():
    return _load(MARKETPLACE)["plugins"]


def test_every_plugin_dir_listed_once():
    names = [e["name"] for e in _entries()]
    assert len(names) == len(set(names)), "duplicate marketplace entries"
    dirs = [p.name for p in _plugin_dirs()]
    assert dirs, "no plugin directories found"
    assert sorted(names) == sorted(dirs)


def test_no_version_field_anywhere():
    assert "version" not in _load(MARKETPLACE)
    assert "version" not in _load(MARKETPLACE).get("metadata", {})
    for entry in _entries():
        assert "version" not in entry, entry["name"]
    for d in _plugin_dirs():
        assert "version" not in _load(d / ".claude-plugin" / "plugin.json"), d.name


def test_manifest_name_matches_dir():
    assert _load(MARKETPLACE)["name"] == "claude-toolkit"
    for d in _plugin_dirs():
        manifest = _load(d / ".claude-plugin" / "plugin.json")
        assert manifest["name"] == d.name
        assert manifest["description"].strip()
        assert manifest["author"] == _load(MARKETPLACE)["owner"]
        assert manifest["license"] == "MIT"


def test_sources_are_relative_paths():
    for entry in _entries():
        source = entry["source"]
        assert source == f"./plugins/{entry['name']}", entry
        assert (ROOT / source).is_dir()



def test_humanizer_pinned_to_full_sha():
    import re

    server = _load(PLUGINS / "humanizer" / ".mcp.json")["mcpServers"]["humanizer"]
    assert server["command"] == "uvx"
    args = server["args"]
    assert args[-1] == "humanizer-mcp"
    assert re.fullmatch(r"git\+https://github\.com/nicojan/humanizer-mcp@[0-9a-f]{40}", args[args.index("--from") + 1])
    # Without it uv picks the newest local Python, where pydantic-core may have
    # no wheel and the install dies on a Rust source build.
    assert args[args.index("--python") + 1] == "3.12"



# --- tools/validate_manifests.py -------------------------------------------

import subprocess
import sys

import pytest

sys.path.insert(0, str(ROOT / "tools"))
import validate_manifests  # noqa: E402

VERSION_MSG = 'No version specified. Consider adding a version following semver (e.g., "1.0.0")'


def _report(warnings=(), errors=(), **extra):
    return {"success": False, "strict": True, "manifest": {"errors": list(errors), "warnings": list(warnings)}, **extra}


def _version(path="version"):
    return {"path": path, "message": VERSION_MSG, "code": None}


def _run(monkeypatch, stdout, returncode=0, stderr=""):
    def fake(*args, **kwargs):
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)

    monkeypatch.setattr(validate_manifests.subprocess, "run", fake)
    return validate_manifests.validate(ROOT)


def test_validate_passes_lone_version_warnings(monkeypatch):
    plugin = _report([_version()])
    market = _report([_version("plugins[0] plugin.json \u2192 version"), _version("plugins[2] plugin.json \u2192 version")])
    assert _run(monkeypatch, json.dumps(plugin), 1) == []
    assert _run(monkeypatch, json.dumps(market), 1) == []


def test_validate_passes_clean_report(monkeypatch):
    clean = _report()
    clean["success"] = True
    assert _run(monkeypatch, json.dumps(clean), 0) == []


BAD_REPORTS = {
    "empty stdout": ("", 0),
    "not json": ("oops", 0),
    "non-dict report": ("[]", 0),
    "empty object": ("{}", 0),
    "success false with error key": ('{"success": false, "error": "boom"}', 1),
    "manifest error": (json.dumps(_report(errors=[{"path": "name", "message": "bad"}])), 1),
    "non-zero exit, clean JSON": (json.dumps({**_report(), "success": True}), 1),
    "success false, no findings": (json.dumps(_report()), 0),
    "schema_version warning": (json.dumps(_report([{"path": "schema_version", "message": VERSION_MSG}])), 1),
    "invalid semver message": (json.dumps(_report([{"path": "version", "message": "Invalid semver: x"}])), 1),
    "component warning in sibling key": (
        json.dumps(_report([_version()], contents=[{"warnings": [{"path": "skills/x", "message": "bad"}]}])),
        1,
    ),
    "version warning plus other warning": (json.dumps(_report([_version(), {"path": "description", "message": "m"}])), 1),
}


@pytest.mark.parametrize("stdout,returncode", BAD_REPORTS.values(), ids=BAD_REPORTS.keys())
def test_validate_rejects_bad_reports(monkeypatch, stdout, returncode):
    assert _run(monkeypatch, stdout, returncode)


# --- the real CLI against a deliberately broken copy -------------------------

import shutil  # noqa: E402

needs_claude = pytest.mark.skipif(shutil.which("claude") is None, reason="claude CLI not installed")


def _broken_frontmatter(plugin):
    (plugin / "skills" / "handoff" / "SKILL.md").write_text(
        "---\nname: handoff\ndescription: [unclosed: bad\n  - : x\n---\nBody.\n", encoding="utf-8")


def _bad_hook_event(plugin):
    path = plugin / "hooks" / "hooks.json"
    hooks = _load(path)["hooks"]
    renamed = {("SessionBegin" if k == "SessionStart" else k): v for k, v in hooks.items()}
    path.write_text(json.dumps({"hooks": renamed}), encoding="utf-8")


@needs_claude
@pytest.mark.parametrize("breaker", [None, _broken_frontmatter, _bad_hook_event],
                         ids=["pristine-control", "broken-frontmatter", "bad-hook-event"])
def test_real_validate_fails_a_malformed_plugin_copy(tmp_path, breaker):
    plugin = tmp_path / "handoff"
    shutil.copytree(PLUGINS / "handoff", plugin, ignore=shutil.ignore_patterns("__pycache__"))
    if breaker is None:
        assert validate_manifests.validate(plugin) == []
    else:
        breaker(plugin)
        assert validate_manifests.validate(plugin), f"{breaker.__name__} was not caught"
