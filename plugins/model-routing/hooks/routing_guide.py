#!/usr/bin/env python3
"""SessionStart: inject the model-routing guide as additional context.

Fails open and silent: any error means no output and exit 0.
"""

import json
import sys
from pathlib import Path

GUIDE = Path(__file__).resolve().with_name("routing-guide.md")


def main():
    try:
        text = GUIDE.read_text(encoding="utf-8")
        if not text.strip():
            return 0
        payload = {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}
        sys.stdout.write(json.dumps(payload))
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
