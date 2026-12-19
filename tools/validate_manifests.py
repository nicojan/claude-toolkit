"""Run `claude plugin validate --strict` on the marketplace and every plugin.

Strict semantics (any error or warning fails) except for the one expected
"No version specified" warning: this repo deliberately never sets `version`,
so every commit counts as a new version.

The whole JSON report is walked, so findings are caught wherever they sit.
Anything unexpected (bad exit code, unparseable output, missing section,
success not exactly True with nothing explaining it) fails.

The `directory` section is skipped: it holds advisory plugin-directory checks
(README, icon) that only gate with `--profile directory`, which is not used here.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Pinned from real `claude plugin validate --strict --json` output.
# Marketplace form: "plugins[0] plugin.json → version"; plugin form: "version".
VERSION_PATH = re.compile(r"(plugins\[\d+\] plugin\.json → )?version")
VERSION_MESSAGE = (
    'No version specified. Consider adding a version following semver (e.g., "1.0.0")'
)
SKIPPED_KEYS = {"directory"}


def is_allowed_version_warning(finding):
    return (
        isinstance(finding, dict)
        and VERSION_PATH.fullmatch(str(finding.get("path", ""))) is not None
        and finding.get("message") == VERSION_MESSAGE
    )


def collect_findings(node, where="$"):
    """Yield (location, kind, finding) for every error/warning anywhere in node."""
    if isinstance(node, dict):
        for key, value in node.items():
            if where == "$" and key in SKIPPED_KEYS:
                continue
            here = f"{where}.{key}"
            if key in ("errors", "warnings") and isinstance(value, list):
                for item in value:
                    yield here, key, item
            elif key in ("error", "errors", "warnings") and value:
                yield here, key, value
            else:
                yield from collect_findings(value, here)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from collect_findings(value, f"{where}[{index}]")


def problems_in(report, returncode):
    if not isinstance(report, dict):
        return [f"report is not a JSON object: {type(report).__name__}"]
    manifest = report.get("manifest")
    if not isinstance(manifest, dict) or not all(
        isinstance(manifest.get(k), list) for k in ("errors", "warnings")
    ):
        return ["report lacks the expected manifest.errors / manifest.warnings lists"]
    problems = []
    allowed = 0
    for location, kind, finding in collect_findings(report):
        if kind == "warnings" and is_allowed_version_warning(finding):
            allowed += 1
        else:
            problems.append(f"{kind[:-1] if kind.endswith('s') else kind} at {location}: {finding}")
    if problems:
        return problems
    if allowed:
        return []  # --strict makes exit 1 / success:false expected for these alone
    if returncode != 0 or report.get("success") is not True:
        return [f"exit {returncode}, success={report.get('success')!r} with no findings"]
    return []


def run_validate(target):
    return subprocess.run(
        ["claude", "plugin", "validate", str(target), "--strict", "--json"],
        capture_output=True, text=True, cwd=ROOT,
    )


def validate(target, runner=run_validate):
    proc = runner(target)
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return [f"unparseable output (exit {proc.returncode}): {proc.stdout[:200]}{proc.stderr[:200]}"]
    return problems_in(report, proc.returncode)


def main():
    targets = [ROOT, *sorted((ROOT / "plugins").glob("*/"))]
    failed = False
    for target in targets:
        problems = validate(target)
        print(f"{'FAIL' if problems else 'ok  '} {target.relative_to(ROOT) if target != ROOT else '.'}")
        for p in problems:
            print(f"  {p}")
        failed = failed or bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
