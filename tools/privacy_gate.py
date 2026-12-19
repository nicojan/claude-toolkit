#!/usr/bin/env python3
"""Local privacy gate: blocks private names, emails and session links from a public repo.

Usage:
  privacy_gate.py files [--staged] [-0] [--] <path>...
  privacy_gate.py message <msg-file>
  privacy_gate.py push [<remote-name> [<url>]]   (git pre-push stdin lines)
  privacy_gate.py ci              (tracked tree plus commit metadata for env GATE_RANGE)

Commit scans (push, ci) also reject a commit whose author or committer date has a UTC
offset other than +0000 (`commit-<sha7>:1: non-UTC timestamp`; the offset is never printed; in ci mode a merge
committed by GitHub is exempt, since its offset is the merging account's and cannot be set),
because a local offset leaks the committer's location. Commit with `TZ=UTC git commit`.
Exit codes: 0 clean, 1 hit, 2 configuration error.
Output on a hit is `path:line: <rule>`; the matched text is never printed.
Denylist: env PRIVACY_DENYLIST, else ~/.config/claude-toolkit/denylist.txt.
  One term per line; blank lines and lines starting with `#` are skipped. Matching is
  case-insensitive, bounded at word-character edges, and any inner whitespace matches a
  run of spaces, `_`, `-`, `%20` or no-break spaces.
  `name:<term>`  a name, allowed in the attribution files (README, LICENSE, manifests).
  `case:<term>`  exact case only, same separator and boundary rules.
  The file is read as UTF-8 (a leading BOM is ignored); terms and scanned text are NFC-
  normalised. A BOM, a control character or any other format character (category Cf,
  e.g. U+200B) inside a line, or an inline ` #` comment after a term, is a configuration
  error that names the line number, never its text. Every term is self-checked before a scan.
"""
from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import NamedTuple

MIN_TERMS = 5
DEFAULT_DENYLIST = Path.home() / ".config" / "claude-toolkit" / "denylist.txt"
NAME_PREFIX = "name:"
CASE_PREFIX = "case:"
BOM = "\ufeff"
INLINE_COMMENT = re.compile(r"\s#")
ALLOWED_EMAILS = ("hi" + "@nicojan.com",)
ALLOWED_EMAIL_SUFFIX = "@users.noreply.github.com"
WEB_FLOW_EMAIL = "noreply" + "@github.com"
SESSION_MARKER = "claude.ai/code/" + "session_"
NAME_ALLOWLIST = (
    "LICENSE",
    "README.md",
    ".claude-plugin/marketplace.json",
    "plugins/*/.claude-plugin/plugin.json",
)
SEPARATOR = r"(?:\s|_|-|%20|\u00a0)+"
SESSION_RE = re.compile(re.escape(SESSION_MARKER), re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
ZERO_SHA = "0" * 40
UTC_OFFSET = "+0000"


class Term(NamedTuple):
    number: int
    text: str
    name_only: bool
    case_sensitive: bool = False


class Hit(NamedTuple):
    path: str
    line: int
    rule: str


class ConfigError(Exception):
    """Gate misconfiguration (exit 2)."""


def denylist_path() -> Path:
    override = os.environ.get("PRIVACY_DENYLIST")
    return Path(override) if override else DEFAULT_DENYLIST


def _bad_line_reason(line: str) -> str | None:
    if BOM in line:
        return "byte-order mark inside a line"
    if any(unicodedata.category(c) == "Cc" and c != "\t" for c in line):
        return "control character"
    if any(unicodedata.category(c) == "Cf" for c in line):
        return "invisible format character (such as a zero-width space or soft hyphen)"
    entry = line.strip()
    if entry and not entry.startswith("#") and INLINE_COMMENT.search(entry):
        return "inline comment after a term (put comments on their own line)"
    return None


def parse_entry(entry: str) -> tuple[str, bool, bool]:
    """(text, name_only, case_sensitive) from one entry, peeling `name:` and `case:` prefixes."""
    name_only = case_sensitive = False
    while True:
        lowered = entry.lower()
        if lowered.startswith(NAME_PREFIX) and not name_only:
            name_only, entry = True, entry[len(NAME_PREFIX):].strip()
        elif lowered.startswith(CASE_PREFIX) and not case_sensitive:
            case_sensitive, entry = True, entry[len(CASE_PREFIX):].strip()
        else:
            return entry, name_only, case_sensitive


def load_terms(path: Path) -> list[Term]:
    try:
        raw = path.read_bytes().decode("utf-8-sig")
    except (OSError, UnicodeDecodeError):
        raise ConfigError("denylist missing, unreadable or not UTF-8") from None
    terms: list[Term] = []
    for number, line in enumerate(raw.split("\n"), start=1):
        reason = _bad_line_reason(line.removesuffix("\r"))
        if reason:
            raise ConfigError(f"denylist line {number}: {reason}")
        entry = unicodedata.normalize("NFC", line.strip())
        if not entry or entry.startswith("#"):
            continue
        text, name_only, case_sensitive = parse_entry(entry)
        if text:
            terms.append(Term(len(terms) + 1, text, name_only, case_sensitive))
    if not terms:
        raise ConfigError("denylist has no terms")
    if len(terms) < MIN_TERMS:
        raise ConfigError(f"denylist has fewer than {MIN_TERMS} terms")
    return terms


def term_pattern(term: Term) -> re.Pattern[str]:
    """Case-insensitive unless `case:`; boundaries only at word-character edges; inner whitespace is any separator run."""
    tokens = [re.escape(token) for token in term.text.split()]
    before = r"(?<!\w)" if re.match(r"\w", term.text[0]) else ""
    after = r"(?!\w)" if re.match(r"\w", term.text[-1]) else ""
    flags = 0 if term.case_sensitive else re.IGNORECASE
    return re.compile(before + SEPARATOR.join(tokens) + after, flags)


def is_name_allowlisted(path: str) -> bool:
    clean = path.replace("\\", "/").removeprefix("./")
    return any(fnmatch.fnmatchcase(clean, pattern) for pattern in NAME_ALLOWLIST)


def email_allowed(address: str) -> bool:
    lowered = address.lower()
    return lowered in ALLOWED_EMAILS or lowered.endswith(ALLOWED_EMAIL_SUFFIX)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def scan_text(path: str, text: str, terms: list[Term]) -> list[Hit]:
    """Scan the whole text (so wrapped multi-word terms match); lines come from offsets."""
    allow_names = is_name_allowlisted(path)
    text = unicodedata.normalize("NFC", text)
    found: set[tuple[int, str]] = set()
    for term in terms:
        if term.name_only and allow_names:
            continue
        for match in term_pattern(term).finditer(text):
            found.add((line_of(text, match.start()), f"denylist term #{term.number}"))
    for match in EMAIL_RE.finditer(text):
        if not email_allowed(match.group()):
            found.add((line_of(text, match.start()), "private-email"))
    for match in SESSION_RE.finditer(text):
        found.add((line_of(text, match.start()), "session-link"))
    return [Hit(path, line, rule) for line, rule in sorted(found)]


def redact(path: str) -> str:
    return "path#" + hashlib.sha256(path.encode("utf-8", "replace")).hexdigest()[:8]


def scan_path(path: str, terms: list[Term]) -> tuple[str, list[str]]:
    """Scan the path string itself. Returns (safe label, rules hit); a hit redacts the label."""
    rules = [h.rule for h in scan_text("path", path, terms)]
    label = redact(path) if rules else path
    if ".claude" in path.replace("\\", "/").split("/")[:-1]:
        rules.append("dot-claude-path")
    return label, rules


def scan_named(path: str, text: str, terms: list[Term], prefix: str = "") -> list[Hit]:
    """Scan a file's path and content; hits carry a redacted label if the path itself hits."""
    label, rules = scan_path(path, terms)
    hits = [Hit(prefix + label, 1, rule) for rule in rules]
    hits += [h._replace(path=prefix + label) for h in scan_text(path, text, terms)]
    return hits


def selfcheck(terms: list[Term]) -> None:
    """Prove the matcher works: a synthetic line holding each term must hit that term."""
    for term in terms:
        probe = f"synthetic line with {term.text} inside\n"
        rule = f"denylist term #{term.number}"
        if not any(h.rule == rule for h in scan_text("selfcheck.txt", probe, terms)):
            raise ConfigError(f"selfcheck failed: term {term.number} not detected")


def git_bytes(*args: str, check: bool = True) -> bytes:
    result = subprocess.run(["git", *args], capture_output=True)
    if check and result.returncode != 0:
        raise ConfigError(f"git {args[0]} failed")
    return result.stdout


def git_text(*args: str, check: bool = True) -> str:
    return git_bytes(*args, check=check).decode("utf-8", errors="replace")


def read_file(path: str, staged: bool) -> str:
    if staged:
        return git_text("show", f":{path}")
    try:
        return Path(path).read_bytes().decode("utf-8", errors="replace")
    except OSError:
        raise ConfigError("cannot read a file to scan") from None


def scan_files(paths: list[str], staged: bool, terms: list[Term]) -> list[Hit]:
    hits: list[Hit] = []
    for path in paths:
        hits += scan_named(path, read_file(path, staged), terms)
    return hits


def expected_email() -> str:
    value = os.environ.get("GATE_EXPECTED_EMAIL") or git_text("config", "user.email", check=False).strip()
    if not value.lower().endswith(ALLOWED_EMAIL_SUFFIX):
        raise ConfigError("git user.email is not a users.noreply.github.com address")
    return value.lower()


def scan_identity(label: str, role: str, name: str, email: str, terms: list[Term],
                  accepted: tuple[str, ...]) -> list[Hit]:
    hits = [h._replace(path=f"{label}/{role}-name") for h in scan_text("README.md", name, terms)]
    if email.strip().lower() not in accepted:
        hits.append(Hit(f"{label}/{role}-email", 1, "email-mismatch"))
    return hits


def changed_blobs(sha: str) -> list[tuple[str, str]]:
    """(path, new blob sha) for every file added or modified by the commit.

    A merge is diffed against its first parent, so conflict resolutions and evil merges are seen.
    """
    parents = git_text("rev-list", "--parents", "-n", "1", sha).split()[1:]
    if len(parents) > 1:
        args = ["diff-tree", "-r", "-z", "--raw", "--no-renames", parents[0], sha]
    else:
        args = ["diff-tree", "-r", "-z", "--raw", "--no-renames", "--root", "--no-commit-id", sha]
    parts = git_text(*args).split("\0")
    if parts and parts[-1] == "":
        parts.pop()
    if len(parts) % 2:
        raise ConfigError("unparseable git diff-tree output")
    blobs = []
    for index in range(0, len(parts), 2):
        meta = parts[index].split()
        if len(meta) != 5 or not meta[0].startswith(":") or not parts[index + 1]:
            raise ConfigError("unparseable git diff-tree output")
        if meta[1] != "160000" and set(meta[3]) != {"0"}:
            blobs.append((parts[index + 1], meta[3]))
    return blobs


def scan_commit(sha: str, terms: list[Term], expected: str, web_flow: bool = False) -> list[Hit]:
    label = f"commit-{sha[:7]}"
    fields = git_text("log", "-1", "--date=format:%z",
                      "--format=%ae%x00%an%x00%ce%x00%cn%x00%ad%x00%cd%x00%B", sha).split("\0", 6)
    if len(fields) != 7:
        raise ConfigError("unexpected git log output")
    a_email, a_name, c_email, c_name, a_zone, c_zone, body = fields
    # A merge GitHub made (ci only) carries the merging account's local offset, which the
    # merge API gives no way to set; it is checked for everything else, not for its clock.
    github_made = web_flow and c_email == WEB_FLOW_EMAIL
    utc = a_zone == c_zone == UTC_OFFSET
    hits = [] if utc or github_made else [Hit(label, 1, "non-UTC timestamp")]
    committers = (expected, WEB_FLOW_EMAIL) if web_flow else (expected,)
    hits += scan_identity(label, "author", a_name, a_email, terms, (expected,))
    hits += scan_identity(label, "committer", c_name, c_email, terms, committers)
    hits += scan_text(f"{label}/message", body, terms)
    for path, blob in changed_blobs(sha):
        content = git_bytes("cat-file", "blob", blob).decode("utf-8", errors="replace")
        hits += scan_named(path, content, terms, prefix=f"{label}/")
    return hits


def scan_tag(sha: str, terms: list[Term], expected: str) -> list[Hit]:
    label = f"tag-{sha[:7]}"
    head, _, message = git_text("cat-file", "tag", sha).partition("\n\n")
    hits: list[Hit] = []
    tagger = re.search(r"^tagger (.*) <([^>]*)>", head, re.MULTILINE)
    if tagger:
        hits += scan_identity(label, "tagger", tagger.group(1), tagger.group(2), terms, (expected,))
    return hits + scan_text(f"{label}/message", message, terms)


def outgoing_commits(local_sha: str, remote_sha: str, remote_name: str | None) -> list[str]:
    if remote_sha != ZERO_SHA and git_text("cat-file", "-t", remote_sha, check=False).strip() == "commit":
        return git_text("rev-list", f"{remote_sha}..{local_sha}").split()
    if remote_name:
        return git_text("rev-list", local_sha, "--not", f"--remotes={remote_name}").split()
    return git_text("rev-list", local_sha).split()


def live_push_lines(stdin_text: str) -> list[list[str]]:
    lines = [line.split() for line in stdin_text.splitlines()]
    return [f for f in lines if len(f) == 4 and f[1] != ZERO_SHA]


def scan_push(stdin_text: str, remote_name: str | None, terms: list[Term]) -> list[Hit]:
    lines = live_push_lines(stdin_text)
    if not lines:
        return []
    expected = expected_email()
    hits: list[Hit] = []
    seen: set[str] = set()
    for _local_ref, local_sha, remote_ref, remote_sha in lines:
        hits += scan_text("remote-ref", remote_ref, terms)
        if git_text("cat-file", "-t", local_sha, check=False).strip() == "tag":
            hits += scan_tag(local_sha, terms, expected)
        for sha in outgoing_commits(local_sha, remote_sha, remote_name):
            if sha not in seen:
                seen.add(sha)
                hits += scan_commit(sha, terms, expected)
    return hits


def scan_ci(terms: list[Term]) -> list[Hit]:
    tracked = git_bytes("ls-files", "-z").decode("utf-8", errors="replace").split("\0")
    hits = scan_files([p for p in tracked if p], False, terms)
    expected = expected_email()
    rng = os.environ.get("GATE_RANGE")
    revs = git_text("rev-list", rng).split() if rng else git_text("rev-list", "--all").split()
    for sha in revs:
        hits += scan_commit(sha, terms, expected, web_flow=True)
    return hits


def scan_message(path: str, terms: list[Term]) -> list[Hit]:
    # Every line counts: git keeps `#` lines unless the editor cleanup runs.
    return scan_text(path, read_file(path, False), terms)


def parse_files_args(args: list[str]) -> tuple[bool, bool, list[str]]:
    staged = zero = False
    paths: list[str] = []
    for index, arg in enumerate(args):
        if arg == "--":
            paths += args[index + 1:]
            break
        if arg == "--staged":
            staged = True
        elif arg == "-0":
            zero = True
        else:
            paths.append(arg)
    return staged, zero, paths


def dispatch(command: str, args: list[str], terms: list[Term]) -> list[Hit]:
    if command == "files":
        staged, zero, paths = parse_files_args(args)
        if zero:
            paths += [p for p in sys.stdin.buffer.read().decode("utf-8", errors="replace").split("\0") if p]
        return scan_files(paths, staged, terms)
    if command == "message" and len(args) == 1:
        return scan_message(args[0], terms)
    if command == "push":
        return scan_push(sys.stdin.read(), args[0] if args else None, terms)
    if command == "ci":
        return scan_ci(terms)
    raise ConfigError("usage: privacy_gate.py files|message|push|ci ...")


def main(argv: list[str]) -> int:
    try:
        if not argv:
            raise ConfigError("usage: privacy_gate.py files|message|push|ci ...")
        terms = load_terms(denylist_path())
        selfcheck(terms)
        hits = dispatch(argv[0], argv[1:], terms)
    except ConfigError as error:
        print(f"privacy_gate: {error}", file=sys.stderr)
        return 2
    for hit in hits:
        print(f"{hit.path}:{hit.line}: {hit.rule}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
