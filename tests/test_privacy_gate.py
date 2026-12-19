"""Tests for tools/privacy_gate.py.

Every test uses a temp denylist via PRIVACY_DENYLIST; the real one is never read.
Addresses and the session-link marker are assembled from parts so this file does
not trip the gate it tests.
"""
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parent.parent / "tools" / "privacy_gate.py"
AT = "@"
SESSION = "claude.ai/code/" + "session_x"
PRIVATE_EMAIL = "someone" + AT + "private.example"
PUBLIC_EMAIL = "hi" + AT + "nicojan.com"
NOREPLY_EMAIL = "12345+me" + AT + "users.noreply.github.com"
TERMS = ["zebrafish", "name:Jane Roe", "quokka", "narwhal", "axolotl"]
ZERO = "0" * 40
WEB_FLOW = "noreply" + AT + "github.com"


def load_gate():
    spec = importlib.util.spec_from_file_location("privacy_gate", GATE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_denylist(tmp_path: Path, terms=TERMS, name="denylist.txt") -> Path:
    path = tmp_path / name
    path.write_text("# comment\n\n" + "\n".join(terms) + "\n")
    return path


def run_gate(args, denylist, cwd, stdin=None, env=None):
    full_env = {**os.environ, "PRIVACY_DENYLIST": str(denylist)}
    full_env.pop("GATE_RANGE", None)
    full_env.update(env or {})
    return subprocess.run(
        [sys.executable, str(GATE), *args],
        cwd=cwd, input=stdin, capture_output=True, text=True, env=full_env,
    )


def git(cwd, *args, env=None):
    full_env = {**os.environ, "TZ": "UTC", **(env or {})}
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *args],
        cwd=cwd, capture_output=True, text=True, env=full_env, check=True,
    )
    return result.stdout.strip()


def make_repo(tmp_path: Path, email=NOREPLY_EMAIL, message="chore: init", branch="main"):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", branch)
    git(repo, "config", "user.email", NOREPLY_EMAIL)
    (repo / "a.txt").write_text("hello\n")
    git(repo, "add", "a.txt")
    ident = {
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": email,
    }
    git(repo, "commit", "-q", "-m", message, env=ident)
    return repo, git(repo, "rev-parse", "HEAD")


def ident(email=NOREPLY_EMAIL, name="t"):
    return {
        "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email,
    }


def commit_file(repo, rel, content, message="chore: f", **kwargs):
    target = repo / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content)
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", message, env=ident(**kwargs))
    return git(repo, "rev-parse", "HEAD")


# --- denylist configuration errors -------------------------------------------

def test_missing_denylist_exits_2(tmp_path):
    result = run_gate(["files"], tmp_path / "nope.txt", tmp_path)
    assert result.returncode == 2


def test_empty_denylist_exits_2(tmp_path):
    path = tmp_path / "empty.txt"
    path.write_text("# only a comment\n\n")
    assert run_gate(["files"], path, tmp_path).returncode == 2


def test_denylist_under_min_terms_exits_2(tmp_path):
    path = write_denylist(tmp_path, TERMS[:4])
    assert run_gate(["files"], path, tmp_path).returncode == 2


def test_selfcheck_detects_first_term(tmp_path, monkeypatch):
    gate = load_gate()
    monkeypatch.setenv("PRIVACY_DENYLIST", str(write_denylist(tmp_path)))
    (tmp_path / "ok.md").write_text("nothing here\n")
    assert gate.main(["files", str(tmp_path / "ok.md")]) == 0
    monkeypatch.setattr(gate, "scan_text", lambda path, text, terms: [])
    assert gate.main(["files", str(tmp_path / "ok.md")]) == 2


def write_raw(tmp_path: Path, body: bytes) -> Path:
    path = tmp_path / "raw.txt"
    path.write_bytes(body)
    return path


BASE = "\n".join(TERMS).encode("utf-8") + b"\n"


def test_leading_file_bom_is_accepted(tmp_path):
    deny = write_raw(tmp_path, b"\xef\xbb\xbf" + BASE)
    (tmp_path / "x.md").write_text("a zebrafish\n")
    result = run_gate(["files", "x.md"], deny, tmp_path)
    assert result.returncode == 1 and "denylist term #1" in result.stdout


@pytest.mark.parametrize("bad, line", [
    (b"zebra\xef\xbb\xbffish\n", 6),        # a BOM inside a term
    (b"\xef\xbb\xbfzebrafish\n", 6),        # a BOM at the start of a later line
    (b"zebra\x07fish\n", 6),                  # a control character
    ("zebra\u200bfish\n".encode(), 6),        # a zero-width space (format character)
    ("zebra\u00adfish\n".encode(), 6),        # a soft hyphen (format character)
    ("zebra\u200dfish\n".encode(), 6),        # a zero-width joiner (format character)
    (b"zebrafish # my note\n", 6),             # an inline comment
    (b"# ok comment\nquokka\t# note\n", 7),  # an inline comment after a tab
])
def test_malformed_term_line_exits_2_naming_line_not_text(tmp_path, bad, line):
    deny = write_raw(tmp_path, BASE + bad)
    (tmp_path / "x.md").write_text("clean\n")
    result = run_gate(["files", "x.md"], deny, tmp_path)
    assert result.returncode == 2
    assert f"line {line}" in result.stderr
    assert "zebra" not in result.stderr and "quokka" not in result.stderr
    assert "note" not in result.stderr


def test_terms_and_text_are_nfc_normalised(tmp_path):
    decomposed = "cafe\u0301"   # e + combining acute
    composed = "caf\u00e9"
    deny = write_denylist(tmp_path, [decomposed, *TERMS[1:]])
    (tmp_path / "x.md").write_text(f"at the {composed} today\n")
    assert run_gate(["files", "x.md"], deny, tmp_path).returncode == 1
    deny2 = write_denylist(tmp_path, [composed, *TERMS[1:]], name="d2.txt")
    (tmp_path / "y.md").write_text(f"at the {decomposed} today\n")
    assert run_gate(["files", "y.md"], deny2, tmp_path).returncode == 1


def test_case_term_matches_exact_case_only(tmp_path):
    deny = write_denylist(tmp_path, [*TERMS, "case:Pangolin"])
    (tmp_path / "hit.md").write_text("one\nby Pangolin, here\n")
    (tmp_path / "ok.md").write_text("pangolin facts and PANGOLIN scales\n")
    (tmp_path / "edge.md").write_text("Pangolins and unPangolin\n")
    result = run_gate(["files", "hit.md"], deny, tmp_path)
    assert result.returncode == 1 and "hit.md:2: denylist term #6" in result.stdout
    assert run_gate(["files", "ok.md"], deny, tmp_path).returncode == 0
    assert run_gate(["files", "edge.md"], deny, tmp_path).returncode == 0


def test_case_term_uses_separator_rules(tmp_path):
    gate = load_gate()
    terms = gate.load_terms(write_denylist(tmp_path, [*TERMS, "case:Big Co"]))
    assert terms[-1].case_sensitive and terms[-1].text == "Big Co"
    assert gate.scan_text("x.md", "a Big_Co b\nBig%20Co\n", terms)
    assert not gate.scan_text("x.md", "a big co b\n", terms)


def test_selfcheck_covers_every_term(tmp_path, monkeypatch):
    gate = load_gate()
    terms = gate.load_terms(write_denylist(tmp_path))
    gate.selfcheck(terms)
    real = gate.scan_text

    def blind_to_last(path, text, ts):
        return [h for h in real(path, text, ts) if h.rule != f"denylist term #{len(ts)}"]
    monkeypatch.setattr(gate, "scan_text", blind_to_last)
    with pytest.raises(gate.ConfigError) as err:
        gate.selfcheck(terms)
    assert f"term {len(terms)}" in str(err.value)


# --- file scanning ------------------------------------------------------------

def test_clean_file_passes(tmp_path):
    (tmp_path / "ok.md").write_text("all good\n")
    result = run_gate(["files", "ok.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 0


def test_hit_names_file_and_line_not_term(tmp_path):
    (tmp_path / "x.md").write_text("one\ntwo\nmy ZebraFish is here\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert "x.md:3:" in result.stdout
    assert "denylist term #1" in result.stdout
    assert "zebrafish" not in (result.stdout + result.stderr).lower()


def test_word_boundary(tmp_path):
    (tmp_path / "x.md").write_text("zebrafishes and unzebrafish\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 0


def test_name_term_allowed_in_readme_rejected_elsewhere(tmp_path):
    deny = write_denylist(tmp_path)
    (tmp_path / "plugins/p/.claude-plugin").mkdir(parents=True)
    allowed = ["README.md", "LICENSE", "plugins/p/.claude-plugin/plugin.json"]
    for rel in allowed:
        (tmp_path / rel).write_text("by Jane Roe\n")
    (tmp_path / "notes.md").write_text("by Jane Roe\n")
    assert run_gate(["files", *allowed], deny, tmp_path).returncode == 0
    result = run_gate(["files", "notes.md"], deny, tmp_path)
    assert result.returncode == 1
    assert "notes.md:1: denylist term #2" in result.stdout
    assert "Jane" not in result.stdout


def test_private_email_rejected(tmp_path):
    (tmp_path / "x.md").write_text("ok\n" + "mail " + PRIVATE_EMAIL + "\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert "x.md:2: private-email" in result.stdout
    assert "private.example" not in result.stdout


def test_public_and_noreply_email_allowed(tmp_path):
    (tmp_path / "x.md").write_text(f"{PUBLIC_EMAIL}\n{NOREPLY_EMAIL}\n{PUBLIC_EMAIL.upper()}\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 0


def test_session_link_in_file_rejected(tmp_path):
    (tmp_path / "x.md").write_text(f"see https://{SESSION}\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert "x.md:1: session-link" in result.stdout


def test_dot_claude_path_rejected(tmp_path):
    deny = write_denylist(tmp_path)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude/settings.json").write_text("{}\n")
    result = run_gate(["files", ".claude/settings.json"], deny, tmp_path)
    assert result.returncode == 1
    assert "dot-claude-path" in result.stdout
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin/marketplace.json").write_text("{}\n")
    assert run_gate(["files", ".claude-plugin/marketplace.json"], deny, tmp_path).returncode == 0


def test_staged_scan_reads_index_not_worktree(tmp_path):
    repo, _ = make_repo(tmp_path)
    deny = write_denylist(tmp_path)
    (repo / "s.md").write_text("quokka\n")
    git(repo, "add", "s.md")
    (repo / "s.md").write_text("clean now\n")
    result = run_gate(["files", "--staged", "s.md"], deny, repo)
    assert result.returncode == 1
    assert "s.md:1: denylist term #3" in result.stdout


def test_staged_paths_from_stdin_nul_separated(tmp_path):
    repo, _ = make_repo(tmp_path)
    (repo / "my file.md").write_text("narwhal\n")
    git(repo, "add", "my file.md")
    result = run_gate(["files", "--staged", "-0"], write_denylist(tmp_path), repo,
                      stdin="my file.md\0")
    assert result.returncode == 1
    assert "my file.md:1:" in result.stdout


# --- commit messages ----------------------------------------------------------

def test_session_link_in_message_rejected(tmp_path):
    msg = tmp_path / "MSG"
    msg.write_text(f"feat: x\n\nClaude-Session: https://{SESSION}\n")
    result = run_gate(["message", str(msg)], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert ":3: session-link" in result.stdout


def test_message_hash_line_scanned(tmp_path):
    msg = tmp_path / "MSG"
    msg.write_text("feat: x\n#12 for Jane Roe\n")
    result = run_gate(["message", str(msg)], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert ":2: denylist term #2" in result.stdout


def test_message_denylist_hit(tmp_path):
    msg = tmp_path / "MSG"
    msg.write_text("feat: x\n\nfor the quokka\n")
    result = run_gate(["message", str(msg)], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert "denylist term #3" in result.stdout
    assert "quokka" not in result.stdout


# --- push and ci --------------------------------------------------------------

def push_line(sha, ref="refs/heads/main", remote_sha=ZERO):
    return f"{ref} {sha} {ref} {remote_sha}\n"


def test_push_checks_author_email_message_and_branch(tmp_path):
    repo, sha = make_repo(tmp_path, email=PRIVATE_EMAIL)
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(sha))
    assert result.returncode == 1
    assert "email-mismatch" in result.stdout
    assert "private.example" not in result.stdout


def test_push_clean_commit_passes(tmp_path):
    repo, sha = make_repo(tmp_path)
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(sha))
    assert result.returncode == 0, result.stdout


def test_push_rejects_message_and_branch_name(tmp_path):
    deny = write_denylist(tmp_path)
    repo, sha = make_repo(tmp_path, message="fix: for the axolotl")
    result = run_gate(["push"], deny, repo, stdin=push_line(sha))
    assert result.returncode == 1
    assert "denylist term #5" in result.stdout
    other = tmp_path / "other"
    other.mkdir()
    repo2, sha2 = make_repo(other)
    result = run_gate(["push"], deny, repo2, stdin=push_line(sha2, ref="refs/heads/narwhal-fix"))
    assert result.returncode == 1
    assert "remote-ref" in result.stdout
    assert "narwhal" not in result.stdout


def test_push_skips_commits_already_on_remote(tmp_path):
    repo, sha = make_repo(tmp_path, email=PRIVATE_EMAIL)
    result = run_gate(["push"], write_denylist(tmp_path), repo,
                      stdin=push_line(sha, remote_sha=sha))
    assert result.returncode == 0


def test_push_delete_line_is_ignored(tmp_path):
    repo, _ = make_repo(tmp_path)
    line = f"(delete) {ZERO} refs/heads/old {'1' * 40}\n"
    assert run_gate(["push"], write_denylist(tmp_path), repo, stdin=line).returncode == 0


def test_ci_scans_tracked_files_and_range(tmp_path):
    deny = write_denylist(tmp_path)
    repo, first = make_repo(tmp_path)
    assert run_gate(["ci"], deny, repo).returncode == 0
    (repo / "t.md").write_text("zebrafish\n")
    git(repo, "add", "t.md")
    ident = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": NOREPLY_EMAIL,
             "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": PRIVATE_EMAIL}
    git(repo, "commit", "-q", "-m", "docs: t", env=ident)
    result = run_gate(["ci"], deny, repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 1
    assert "t.md:1: denylist term #1" in result.stdout
    assert "committer-email:1: email-mismatch" in result.stdout


# --- identity, paths, tags and multi-word terms ----------------------------------------------------------------

def test_filename_term_blocked_and_redacted(tmp_path):
    deny = write_denylist(tmp_path)
    name = "jane-roe-notes.md"
    (tmp_path / name).write_text("zebrafish\n")
    result = run_gate(["files", name], deny, tmp_path)
    out = (result.stdout + result.stderr).lower()
    assert result.returncode == 1 and "path#" in out
    assert "jane" not in out and "zebrafish" not in out
    # push: clean content, hit only in the filename
    (tmp_path / "p").mkdir()
    repo, _ = make_repo(tmp_path / "p")
    sha = commit_file(repo, "plugins/tutor/jane-roe-notes.md", "clean\n")
    result = run_gate(["push"], deny, repo, stdin=push_line(sha))
    assert result.returncode == 1
    assert "path#" in result.stdout and "jane" not in result.stdout.lower()
    # ci: tracked file
    result = run_gate(["ci"], deny, repo)
    assert result.returncode == 1
    assert "path#" in result.stdout and "jane" not in result.stdout.lower()


def test_push_scans_content_of_intermediate_commit(tmp_path):
    deny = write_denylist(tmp_path)
    repo, first = make_repo(tmp_path)
    commit_file(repo, "n.md", "ok\nzebrafish\n")
    last = commit_file(repo, "n.md", "ok\n")
    result = run_gate(["push"], deny, repo, stdin=push_line(last, remote_sha=first))
    assert result.returncode == 1
    assert "n.md:2: denylist term #1" in result.stdout
    assert "zebrafish" not in result.stdout
    result = run_gate(["ci"], deny, repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 1 and "n.md:2:" in result.stdout


def test_push_new_branch_ignores_other_remotes(tmp_path):
    deny = write_denylist(tmp_path)
    repo, sha = make_repo(tmp_path, email=PRIVATE_EMAIL)
    git(repo, "update-ref", "refs/remotes/mirror/main", sha)
    assert run_gate(["push", "origin", "u"], deny, repo, stdin=push_line(sha)).returncode == 1
    assert run_gate(["push", "mirror", "u"], deny, repo, stdin=push_line(sha)).returncode == 0


def test_push_rejects_foreign_noreply_author(tmp_path):
    repo, sha = make_repo(tmp_path, email="999+other" + AT + "users.noreply.github.com")
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(sha))
    assert result.returncode == 1 and "author-email:1: email-mismatch" in result.stdout


def test_push_rejects_dotless_email(tmp_path):
    repo, sha = make_repo(tmp_path, email="nico" + AT + "Hostname")
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(sha))
    assert result.returncode == 1 and "email-mismatch" in result.stdout


def test_push_checks_author_name(tmp_path):
    repo, _ = make_repo(tmp_path)
    deny = write_denylist(tmp_path)
    sha = commit_file(repo, "b.txt", "x\n", name="Quokka Q")
    result = run_gate(["push"], deny, repo, stdin=push_line(sha))
    assert result.returncode == 1
    assert "author-name:1: denylist term #3" in result.stdout
    assert "Quokka" not in result.stdout
    # name: terms are allowed in identity names (the owner's own name)
    other = tmp_path / "o"
    other.mkdir()
    repo2, _ = make_repo(other)
    sha2 = commit_file(repo2, "b.txt", "x\n", name="Jane Roe")
    assert run_gate(["push"], deny, repo2, stdin=push_line(sha2)).returncode == 0


def test_push_checks_annotated_tag(tmp_path):
    deny = write_denylist(tmp_path)
    repo, sha = make_repo(tmp_path)
    git(repo, "tag", "-a", "v1", "-m", "release for quokka", env=ident())
    tag = git(repo, "rev-parse", "v1")
    result = run_gate(["push"], deny, repo, stdin=push_line(tag, ref="refs/tags/v1"))
    assert result.returncode == 1
    assert "/message:1: denylist term #3" in result.stdout
    git(repo, "tag", "-a", "v2", "-m", "fine", env=ident(email=PRIVATE_EMAIL))
    tag2 = git(repo, "rev-parse", "v2")
    result = run_gate(["push"], deny, repo, stdin=push_line(tag2, ref="refs/tags/v2"))
    assert result.returncode == 1 and "tagger-email:1: email-mismatch" in result.stdout


def test_push_requires_noreply_user_email(tmp_path):
    repo, sha = make_repo(tmp_path)
    git(repo, "config", "user.email", PRIVATE_EMAIL)
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(sha))
    assert result.returncode == 2


def test_multiword_term_wrapped_across_lines(tmp_path):
    (tmp_path / "x.md").write_text("ok\nJane\nRoe\nJane  Roe\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    assert result.returncode == 1
    assert "x.md:2: denylist term #2" in result.stdout and "x.md:4:" in result.stdout


def test_multiword_term_with_underscore_and_hyphen(tmp_path):
    (tmp_path / "x.md").write_text("jane_roe\njane-roe\njane%20roe\njane\u00a0roe\n")
    result = run_gate(["files", "x.md"], write_denylist(tmp_path), tmp_path)
    for line in (1, 2, 3, 4):
        assert f"x.md:{line}: denylist term #2" in result.stdout


def test_term_with_slash(tmp_path):
    deny = write_denylist(tmp_path, ["/Users/xyz", "kiwi", "lemur", "okapi", "tapir"])
    (tmp_path / "x.md").write_text("see /users/xyz/dev and /Users/xyzzy\n")
    result = run_gate(["files", "x.md"], deny, tmp_path)
    assert result.returncode == 1 and "x.md:1: denylist term #1" in result.stdout


def test_term_with_at(tmp_path):
    deny = write_denylist(tmp_path, ["corp" + AT + "host", "kiwi", "lemur", "okapi", "tapir"])
    (tmp_path / "x.md").write_text("login corp" + AT + "host now\n")
    result = run_gate(["files", "x.md"], deny, tmp_path)
    assert "x.md:1: denylist term #1" in result.stdout and result.returncode == 1


# --- merges, slash terms and the GitHub web-flow committer ----------------------------------------------------------------

def test_push_scans_merge_conflict_resolution(tmp_path):
    deny = write_denylist(tmp_path)
    repo, first = make_repo(tmp_path)
    git(repo, "checkout", "-q", "-b", "side")
    commit_file(repo, "side.txt", "s\n")
    git(repo, "checkout", "-q", "main")
    commit_file(repo, "main.txt", "m\n")
    git(repo, "merge", "-q", "--no-commit", "--no-ff", "side", env=ident())
    (repo / "a.txt").write_text("evil zebrafish merge\n")
    git(repo, "add", "a.txt")
    git(repo, "commit", "-q", "-m", "merge side", env=ident())
    merge = git(repo, "rev-parse", "HEAD")
    result = run_gate(["push"], deny, repo, stdin=push_line(merge, remote_sha=first))
    assert result.returncode == 1
    assert "a.txt:1: denylist term #1" in result.stdout
    assert "zebrafish" not in result.stdout
    result = run_gate(["ci"], deny, repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 1 and "a.txt:1:" in result.stdout


def test_slash_term_matches_inside_longer_path(tmp_path):
    deny = write_denylist(tmp_path, ["/Users/xyz", "kiwi", "lemur", "okapi", "tapir"])
    (tmp_path / "x.md").write_text("/System/Volumes/Data/Users/xyz/x\n")
    result = run_gate(["files", "x.md"], deny, tmp_path)
    assert result.returncode == 1 and "x.md:1: denylist term #1" in result.stdout


def web_flow_repo(tmp_path):
    repo, first = make_repo(tmp_path)
    (repo / "w.txt").write_text("w\n")
    git(repo, "add", "w.txt")
    env = {**ident(), "GIT_COMMITTER_EMAIL": WEB_FLOW}
    git(repo, "commit", "-q", "-m", "Merge pull request", env=env)
    return repo, first, git(repo, "rev-parse", "HEAD")


def test_ci_accepts_github_web_flow_committer(tmp_path):
    deny = write_denylist(tmp_path)
    repo, first, _ = web_flow_repo(tmp_path)
    result = run_gate(["ci"], deny, repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 0, result.stdout
    (repo / "v.txt").write_text("v\n")
    git(repo, "add", "v.txt")
    git(repo, "commit", "-q", "-m", "chore: v", env={**ident(), "GIT_AUTHOR_EMAIL": WEB_FLOW})
    result = run_gate(["ci"], deny, repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 1 and "author-email:1: email-mismatch" in result.stdout


def test_push_rejects_github_web_flow_committer(tmp_path):
    repo, first, last = web_flow_repo(tmp_path)
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(last, remote_sha=first))
    assert result.returncode == 1 and "committer-email:1: email-mismatch" in result.stdout


# --- commit timestamps ---------------------------------------------------------

def shanghai_commit(repo):
    (repo / "tz.txt").write_text("tz\n")
    git(repo, "add", "tz.txt")
    git(repo, "commit", "-q", "-m", "chore: tz", env={**ident(), "TZ": "Asia/Shanghai"})
    return git(repo, "rev-parse", "HEAD")


def test_push_rejects_non_utc_timestamp(tmp_path):
    repo, first = make_repo(tmp_path)
    bad = shanghai_commit(repo)
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(bad, remote_sha=first))
    assert result.returncode == 1
    assert f"commit-{bad[:7]}" in result.stdout and "non-UTC timestamp" in result.stdout
    assert "+0800" not in result.stdout and "0800" not in result.stdout


def test_ci_rejects_non_utc_timestamp(tmp_path):
    repo, first = make_repo(tmp_path)
    bad = shanghai_commit(repo)
    result = run_gate(["ci"], write_denylist(tmp_path), repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 1
    assert f"commit-{bad[:7]}" in result.stdout and "non-UTC timestamp" in result.stdout


def test_utc_timestamps_pass(tmp_path):
    repo, first = make_repo(tmp_path)
    good = commit_file(repo, "u.txt", "u\n")
    deny = write_denylist(tmp_path)
    assert run_gate(["push"], deny, repo, stdin=push_line(good, remote_sha=first)).returncode == 0
    assert run_gate(["ci"], deny, repo).returncode == 0


def test_author_only_non_utc_timestamp_rejected(tmp_path):
    repo, first = make_repo(tmp_path)
    (repo / "t2.txt").write_text("t\n")
    git(repo, "add", "t2.txt")
    git(repo, "commit", "-q", "-m", "chore: t2", env={**ident(), "GIT_AUTHOR_DATE": "2026-01-01T00:00:00+0800"})
    result = run_gate(["ci"], write_denylist(tmp_path), repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 1 and "non-UTC timestamp" in result.stdout


def web_flow_merge_commit(repo, tz="Asia/Shanghai"):
    # What a GitHub squash merge looks like: committer GitHub, stamped with the
    # merging account's local offset, which the API gives no way to set.
    (repo / "wf.txt").write_text("wf\n")
    git(repo, "add", "wf.txt")
    git(repo, "commit", "-q", "-m", "feat: merged (#1)", env={**ident(), "GIT_COMMITTER_EMAIL": WEB_FLOW, "TZ": tz})
    return git(repo, "rev-parse", "HEAD")


def test_ci_accepts_github_merge_commit_offset(tmp_path):
    repo, first = make_repo(tmp_path)
    web_flow_merge_commit(repo)
    result = run_gate(["ci"], write_denylist(tmp_path), repo, env={"GATE_RANGE": f"{first}..HEAD"})
    assert result.returncode == 0, result.stdout


def test_push_still_rejects_offset_even_with_github_committer(tmp_path):
    repo, first = make_repo(tmp_path)
    bad = web_flow_merge_commit(repo)
    result = run_gate(["push"], write_denylist(tmp_path), repo, stdin=push_line(bad, remote_sha=first))
    assert result.returncode == 1 and "non-UTC timestamp" in result.stdout
