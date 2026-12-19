#!/usr/bin/env python3
"""SessionStart: surface an existing HANDOFF.md so it actually gets read.

A handoff that is written but never read is a diary. This hook is the reading half.

Deliberately conservative:
  - Only surfaces a handoff newer than MAX_AGE_DAYS; stale working state misleads.
  - Truncates at MAX_CHARS; the useful part is the top.
  - A repo handoff (<root>/.claude/HANDOFF.md) is read only when git does not track it,
    or the repo sits under a configured trusted root. A tracked file arrives with a clone,
    so its text is not the user's own.
  - Fails open and silent: no handoff, no output, no error.

Config (all keys optional): env CLAUDE_HANDOFF_CONFIG, else ~/.claude/handoff.json
  trusted_roots: [path]           repos under these may surface a tracked handoff
  extra_dirs:    [path]           read-only dirs holding <name>.md copies from elsewhere
  path_aliases:  {from: to}       prefix rewrites applied to the cwd before slugging

Escape hatch: set CLAUDE_HANDOFF_READER_OFF=1 to disable.
"""

import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple, Optional

MAX_AGE_DAYS = 7
MAX_CHARS = 2500
GIT_TIMEOUT_S = 3
REPO_HANDOFF = ".claude/HANDOFF.md"


@dataclass(frozen=True)
class Config:
    trusted_roots: tuple = ()
    extra_dirs: tuple = ()
    path_aliases: tuple = ()  # ((from_prefix, to_prefix), ...)


class Candidate(NamedTuple):
    path: Path
    name: str
    kind: str  # "repo" | "loose" | "extra"


# ---------- config ----------

def _expand(value):
    return str(Path(value).expanduser())


def _absolute_paths(raw):
    """Expanded absolute paths only: a relative entry would depend on the cwd, so it is dropped."""
    if not isinstance(raw, list):
        return ()
    expanded = (Path(_expand(v)) for v in raw if isinstance(v, str) and v)
    return tuple(p for p in expanded if p.is_absolute())


def load_config(path):
    """Config from a JSON file; a missing or invalid file means all defaults."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Config()
    if not isinstance(raw, dict):
        return Config()
    aliases = raw.get("path_aliases")
    pairs = tuple((_expand(k), _expand(v)) for k, v in aliases.items()
                  if isinstance(v, str)) if isinstance(aliases, dict) else ()
    return Config(
        trusted_roots=_absolute_paths(raw.get("trusted_roots")),
        extra_dirs=_absolute_paths(raw.get("extra_dirs")),
        path_aliases=pairs,
    )


def config_path():
    env = os.environ.get("CLAUDE_HANDOFF_CONFIG")
    return Path(env).expanduser() if env else Path.home() / ".claude" / "handoff.json"


# ---------- naming ----------

def repo_root(start):
    """Walk up looking for a .git entry. Returns None if not in a repo."""
    try:
        p = Path(start).resolve()
    except Exception:
        return None
    for candidate in [p, *p.parents]:
        if (candidate / ".git").exists():
            return candidate
    return None


def slug(path):
    text = unicodedata.normalize("NFC", str(path))
    return re.sub(r"[\W_]+", "-", text).strip("-").lower() or "root"


def repo_name(repo):
    name = Path(repo).name
    return "dot-" + name.lstrip(".") if name.startswith(".") else name


def apply_aliases(cwd, aliases):
    """Rewrite the longest matching prefix (on a path boundary); no match returns cwd."""
    text = str(cwd)
    best = None
    for src, dst in aliases:
        src = src.rstrip("/")
        if (text == src or text.startswith(src + "/")) and (best is None or len(src) > len(best[0])):
            best = (src, dst)
    return text if best is None else best[1].rstrip("/") + text[len(best[0]):]


def candidates(cwd, config):
    root = repo_root(cwd)
    loose_name = slug(apply_aliases(cwd, config.path_aliases))
    found = []
    if root:
        found.append(Candidate(root / ".claude" / "HANDOFF.md", repo_name(root), "repo"))
    found.append(Candidate(Path.home() / ".claude" / "handoffs" / f"{loose_name}.md", loose_name, "loose"))
    names = [c.name for c in found]
    found.extend(Candidate(d / f"{n}.md", n, "extra") for d in config.extra_dirs for n in names)
    return found


# ---------- trust ----------

def _is_under(path, base):
    try:
        resolved, root = Path(path).resolve(), Path(base).resolve()
    except (OSError, RuntimeError):
        return False
    return resolved == root or root in resolved.parents


def _git_env():
    """os.environ without any GIT_* variable (a stray GIT_DIR would redirect every query)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


def _git(root, *args):
    """CompletedProcess of a read-only git query in `root`, or None if git could not run.

    `core.fsmonitor=false` stops a downloaded repo's own config from running a program.
    """
    try:
        return subprocess.run(["git", "-C", str(root), "-c", "core.fsmonitor=false", *args],
                              capture_output=True, timeout=GIT_TIMEOUT_S, env=_git_env(),
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None


def is_tracked_by_git(root):
    """True if tracked, False if git says untracked; None if git could not answer.

    The pathspec is case-insensitive so a committed `.claude/handoff.md` still counts on a
    case-insensitive filesystem, where it opens as `.claude/HANDOFF.md`.
    """
    done = _git(root, "ls-files", "--error-unmatch", f":(icase){REPO_HANDOFF}")
    if done is None:
        return None
    if done.returncode == 0:
        return True
    return False if done.returncode == 1 else None


def is_claude_gitlink(root):
    """True if `.claude` is a submodule (mode 160000) in the index; None if git could not answer."""
    done = _git(root, "ls-files", "-s", "--", ".claude")
    if done is None or done.returncode != 0:
        return None
    return any(line.split(" ", 1)[0] == "160000" for line in done.stdout.decode(errors="replace").splitlines())


def _has_exact_entry(directory, name):
    try:
        return name in os.listdir(directory)
    except OSError:
        return False


def is_plain_repo_file(path, root):
    """True only when `path` is exactly <root>/.claude/HANDOFF.md as a real file in real dirs.

    Refuses symlinks on `.claude` or the file, a `.claude` that is its own git checkout (submodule), any resolution that lands elsewhere, and a
    differently-cased on-disk name that a case-insensitive filesystem would still open.
    """
    claude = Path(root) / ".claude"
    handoff = claude / "HANDOFF.md"
    try:
        if claude.is_symlink() or handoff.is_symlink() or os.path.lexists(claude / ".git"):
            return False
        if Path(path).resolve() != Path(root).resolve() / ".claude" / "HANDOFF.md":
            return False
    except (OSError, RuntimeError):
        return False
    return _has_exact_entry(root, ".claude") and _has_exact_entry(claude, "HANDOFF.md")


def is_trusted_repo_file(path, root, config):
    """A plain, untracked file (or any plain file under a trusted root) is trusted; doubt is not."""
    if not is_plain_repo_file(path, root):
        return False
    if any(_is_under(root, base) for base in config.trusted_roots):
        return True
    return is_claude_gitlink(root) is False and is_tracked_by_git(root) is False


# ---------- notes ----------

TRUNCATED_TAIL = "\n…(truncated; read the file for the rest)"


def _clip(prefix):
    text = prefix.text[:MAX_CHARS]
    return text + TRUNCATED_TAIL if prefix.capped or len(prefix.text) > MAX_CHARS else text


def _age_label(age_days):
    return "today" if age_days < 1 else f"{int(age_days)}d ago"


def local_note(path, age_days, prefix):
    return (
        f"A handoff from a previous session is present at {path} "
        f"(written {_age_label(age_days)}). It records in-flight state: the next action, what was "
        f"done but never verified, and what was decided or ruled out.\n\n"
        f"Treat the 'Unverified' items as unverified. Re-check them before "
        f"building on them or reporting them as done. Do not assume the handoff "
        f"is still accurate if the working tree has moved since.\n\n"
        f"---\n{_clip(prefix)}\n---"
    )


def extra_note(path, age_days, prefix, has_local):
    adjective = "a newer handoff" if has_local else "a handoff"
    return (
        f"There is {adjective} at {path} (written {_age_label(age_days)}). This copy came from the "
        f"configured extra location and is read-only here: do not edit it. Read it, and carry its "
        f"threads forward when you next write your own.\n\n"
        f"---\n{_clip(prefix)}\n---"
    )


def _fresh_age(path, now):
    """(age_days, mtime) for a regular file inside the age window, else None."""
    try:
        if not path.is_file():
            return None
        mtime = path.stat().st_mtime
    except OSError:
        return None
    age_days = (now - mtime) / 86400
    return None if age_days > MAX_AGE_DAYS else (age_days, mtime)


class Prefix(NamedTuple):
    text: str
    capped: bool  # the byte cap was reached, so the file may hold more


READ_CAP_BYTES = MAX_CHARS * 4


def _read_prefix(path):
    """A bounded, stripped prefix of the file. Never follows a symlink, never reads it all."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            raw = handle.read(READ_CAP_BYTES)
    except OSError:
        return Prefix("", False)
    return Prefix(raw.decode("utf-8", errors="replace").strip(), len(raw) == READ_CAP_BYTES)


def permitted_local(cand, config, now):
    """(age_days, mtime) when a repo or loose candidate may be surfaced, else None.

    The one gate for local files: a plain non-symlink file, fresh, and trusted for its kind.
    Order matters: lstat/listdir checks, then freshness, then the git subprocess.
    """
    if cand.kind == "extra":
        return None
    if cand.kind == "repo" and not is_plain_repo_file(cand.path, cand.path.parents[1]):
        return None
    try:
        if cand.path.is_symlink():
            return None
    except OSError:
        return None
    fresh = _fresh_age(cand.path, now)
    if not fresh:
        return None
    if cand.kind == "repo" and not is_trusted_repo_file(cand.path, cand.path.parents[1], config):
        return None
    return fresh


def local_handoff(cands, config, now):
    """The note for the first fresh, permitted local handoff, else None."""
    for cand in cands:
        fresh = permitted_local(cand, config, now)
        if not fresh:
            continue
        prefix = _read_prefix(cand.path)
        if prefix.text:
            return local_note(cand.path, fresh[0], prefix)
    return None


def extra_handoffs(cands, config, now):
    """Notes for extra-dir copies that are fresh and newer than the same-named permitted local file.

    Only a local file that would itself be surfaced can suppress an extra copy, so a refused
    repo file or a symlinked loose file never hides one.
    """
    local_mtimes = {}
    for cand in cands:
        fresh = permitted_local(cand, config, now)
        if fresh and cand.name not in local_mtimes:
            local_mtimes = {**local_mtimes, cand.name: fresh[1]}
    notes = []
    for cand in cands:
        if cand.kind != "extra":
            continue
        fresh = _fresh_age(cand.path, now)
        local = local_mtimes.get(cand.name)
        if not fresh or not (local is None or fresh[1] > local):
            continue
        prefix = _read_prefix(cand.path)
        if prefix.text:
            notes.append(extra_note(cand.path, fresh[0], prefix, local is not None))
    return notes


def build_context(cwd, config, now) -> Optional[str]:
    """The text to inject, or None. A failure in one part never removes the other."""
    cands = candidates(cwd, config)
    parts = []
    for produce in (lambda: [local_handoff(cands, config, now)], lambda: extra_handoffs(cands, config, now)):
        try:
            parts.extend(n for n in produce() if n)
        except Exception:
            pass
    return "\n\n".join(parts) if parts else None


def main():
    if os.environ.get("CLAUDE_HANDOFF_READER_OFF") == "1":
        sys.exit(0)
    try:
        event = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    try:
        cwd = event.get("cwd") if isinstance(event, dict) else None
        context = build_context(cwd or os.getcwd(), load_config(config_path()), time.time())
        if context:
            json.dump({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                              "additionalContext": context}}, sys.stdout)
    except Exception:
        pass  # fail open and silent
    sys.exit(0)


if __name__ == "__main__":
    main()
