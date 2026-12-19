"""The workflow runs with the repo's secret, so everything it pulls in is pinned:
actions by full commit SHA (a tag can be moved), tools by exact version."""

import re
from pathlib import Path

CI = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


def test_actions_pinned_to_full_sha():
    uses = re.findall(r"^\s*-?\s*uses:\s*(\S+)", CI, flags=re.M)
    assert uses, "no actions found"
    for ref in uses:
        assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", ref), f"not pinned to a commit SHA: {ref}"


def test_tools_pinned_to_exact_versions():
    assert re.search(r"pip install pytest==\d+(\.\d+)+\b", CI)
    # The version sits in an env var: a package name joined to a version by an at sign reads as an email to the privacy gate.
    assert re.search(r'CLAUDE_CODE_VERSION: "\d+(\.\d+)+"', CI)
    assert 'npm i -g "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}"' in CI


def test_permissions_read_only():
    block = re.search(r"^permissions:\n((?:  .*\n)+)", CI, flags=re.M).group(1)
    grants = dict(re.findall(r"^  ([\w-]+):\s*(\w+)", block, flags=re.M))
    assert grants == {"contents": "read", "pull-requests": "read"}
