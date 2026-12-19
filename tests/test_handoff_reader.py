import importlib.util
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "plugins" / "handoff" / "hooks" / "handoff_reader.py"
DAY = 86400
NOW = 2_000_000_000.0


def _load_module():
    spec = importlib.util.spec_from_file_location("handoff_reader", HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hr = _load_module()


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("CLAUDE_HANDOFF_READER_OFF", raising=False)
    monkeypatch.delenv("CLAUDE_HANDOFF_CONFIG", raising=False)
    return h


def _git_init(path):
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", str(path)], check=True, stdin=subprocess.DEVNULL)


def _write(path, text, age_days=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    stamp = NOW - age_days * DAY
    os.utime(path, (stamp, stamp))
    return path


def _repo_with_handoff(tmp_path, text="repo handoff body", age_days=0.5, name="proj"):
    repo = tmp_path / name
    _git_init(repo)
    _write(repo / ".claude" / "HANDOFF.md", text, age_days)
    return repo


def _track(repo):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "1+t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "1+t@users.noreply.github.com"}
    subprocess.run(["git", "-C", str(repo), "add", "-f", ".claude/HANDOFF.md"], check=True, env=env)


def test_untracked_repo_handoff_surfaces(home, tmp_path):
    repo = _repo_with_handoff(tmp_path)
    out = hr.build_context(str(repo), hr.Config(), NOW)
    assert out and "repo handoff body" in out


def test_tracked_repo_handoff_is_silent(home, tmp_path):
    repo = _repo_with_handoff(tmp_path)
    _track(repo)
    assert hr.build_context(str(repo), hr.Config(), NOW) is None


def test_tracked_repo_handoff_surfaces_under_trusted_root(home, tmp_path):
    repo = _repo_with_handoff(tmp_path)
    _track(repo)
    config = hr.Config(trusted_roots=(tmp_path.resolve(),))
    out = hr.build_context(str(repo), config, NOW)
    assert out and "repo handoff body" in out


def test_trusted_root_compares_path_components_not_string_prefix(home, tmp_path):
    repo = _repo_with_handoff(tmp_path, name="bc")
    _track(repo)
    sibling = tmp_path / "b"
    sibling.mkdir()
    path = repo / ".claude" / "HANDOFF.md"
    assert not hr.is_trusted_repo_file(path, repo, hr.Config(trusted_roots=(sibling,)))
    assert hr.is_trusted_repo_file(path, repo, hr.Config(trusted_roots=(tmp_path,)))


def test_git_failing_to_run_is_not_trusted(home, tmp_path, monkeypatch):
    repo = _repo_with_handoff(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    path = repo / ".claude" / "HANDOFF.md"
    assert hr.is_trusted_repo_file(path, repo, hr.Config()) is False


def test_loose_handoff_surfaces_outside_repo(home, tmp_path):
    cwd = tmp_path / "plain"
    cwd.mkdir()
    loose = home / ".claude" / "handoffs" / f"{hr.slug(cwd)}.md"
    _write(loose, "loose body", 1)
    out = hr.build_context(str(cwd), hr.Config(), NOW)
    assert out and "loose body" in out and str(loose) in out
    assert [c.kind for c in hr.candidates(str(cwd), hr.Config())] == ["loose"]


def test_candidate_kinds_in_repo_with_extra(home, tmp_path):
    repo = _repo_with_handoff(tmp_path)
    extra = tmp_path / "extra"
    kinds = [c.kind for c in hr.candidates(str(repo), hr.Config(extra_dirs=(extra,)))]
    assert kinds == ["repo", "loose", "extra", "extra"]


def test_stale_handoff_is_silent(home, tmp_path):
    repo = _repo_with_handoff(tmp_path, age_days=8)
    assert hr.build_context(str(repo), hr.Config(), NOW) is None


def test_long_handoff_truncated_at_2500_chars(home, tmp_path):
    repo = _repo_with_handoff(tmp_path, text="x" * 4000)
    out = hr.build_context(str(repo), hr.Config(), NOW)
    assert "x" * 2500 in out and "x" * 2501 not in out
    assert "truncated" in out


def test_alias_maps_slug_across_machines(home, tmp_path):
    cwd = tmp_path / "mnt" / "work" / "app"
    cwd.mkdir(parents=True)
    config = hr.Config(path_aliases=((str(tmp_path / "mnt" / "work"), "/shared/dev"),))
    loose = home / ".claude" / "handoffs" / "shared-dev-app.md"
    _write(loose, "aliased body", 1)
    assert hr.candidates(str(cwd), config)[-1].name == "shared-dev-app"
    out = hr.build_context(str(cwd), config, NOW)
    assert out and "aliased body" in out


def _extra_setup(tmp_path, home, extra_age, local_age):
    cwd = tmp_path / "plain"
    cwd.mkdir()
    name = hr.slug(cwd)
    extra = tmp_path / "extra"
    _write(extra / f"{name}.md", "extra body", extra_age)
    _write(home / ".claude" / "handoffs" / f"{name}.md", "local body", local_age)
    return cwd, hr.Config(extra_dirs=(extra,)), extra / f"{name}.md"


def test_extra_dir_newer_copy_surfaces_with_readonly_note(home, tmp_path):
    cwd, config, extra_file = _extra_setup(tmp_path, home, extra_age=1, local_age=3)
    out = hr.build_context(str(cwd), config, NOW)
    assert "extra body" in out and "local body" in out
    assert str(extra_file) in out
    assert "read-only" in out and "extra location" in out


def test_extra_dir_older_copy_is_silent(home, tmp_path):
    cwd, config, _ = _extra_setup(tmp_path, home, extra_age=3, local_age=1)
    out = hr.build_context(str(cwd), config, NOW)
    assert "extra body" not in out and "local body" in out


def test_extra_dir_copy_without_local_surfaces_unless_stale(home, tmp_path):
    cwd = tmp_path / "plain"
    cwd.mkdir()
    extra = tmp_path / "extra"
    _write(extra / f"{hr.slug(cwd)}.md", "extra only", 2)
    config = hr.Config(extra_dirs=(extra,))
    assert "extra only" in hr.build_context(str(cwd), config, NOW)
    os.utime(extra / f"{hr.slug(cwd)}.md", (NOW - 9 * DAY,) * 2)
    assert hr.build_context(str(cwd), config, NOW) is None


def test_missing_and_invalid_config_mean_defaults(tmp_path):
    assert hr.load_config(tmp_path / "absent.json") == hr.Config()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert hr.load_config(bad) == hr.Config()
    wrong = tmp_path / "wrong.json"
    wrong.write_text('["a list"]', encoding="utf-8")
    assert hr.load_config(wrong) == hr.Config()


def test_config_expands_tilde(home, tmp_path):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"trusted_roots": ["~/code"], "extra_dirs": ["~/x"],
                             "path_aliases": {"~/a": "~/b"}}), encoding="utf-8")
    cfg = hr.load_config(f)
    assert cfg.trusted_roots == (home / "code",)
    assert cfg.extra_dirs == (home / "x",)
    assert cfg.path_aliases == ((str(home / "a"), str(home / "b")),)


def _run_main(monkeypatch, capsys, stdin_text):
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin_text))
    with pytest.raises(SystemExit) as exc:
        hr.main()
    return exc.value.code, capsys.readouterr().out


def test_main_prints_nothing_and_exits_0_on_bad_stdin(home, monkeypatch, capsys):
    code, out = _run_main(monkeypatch, capsys, "not json at all")
    assert code == 0 and out == ""


def test_main_off_switch(home, tmp_path, monkeypatch, capsys):
    repo = _repo_with_handoff(tmp_path, age_days=0)
    monkeypatch.setenv("CLAUDE_HANDOFF_READER_OFF", "1")
    code, out = _run_main(monkeypatch, capsys, json.dumps({"cwd": str(repo)}))
    assert code == 0 and out == ""


def test_output_is_sessionstart_additional_context_json(home, tmp_path, monkeypatch, capsys):
    repo = _repo_with_handoff(tmp_path, age_days=0)
    fresh = time.time()
    os.utime(repo / ".claude" / "HANDOFF.md", (fresh, fresh))
    code, out = _run_main(monkeypatch, capsys, json.dumps({"cwd": str(repo)}))
    assert code == 0
    payload = json.loads(out)
    spec = payload["hookSpecificOutput"]
    assert spec["hookEventName"] == "SessionStart"
    assert "repo handoff body" in spec["additionalContext"]


def test_hooks_json_registers_sessionstart_command():
    data = json.loads((HOOK.parent / "hooks.json").read_text(encoding="utf-8"))
    entry = data["hooks"]["SessionStart"][0]["hooks"][0]
    assert entry == {"type": "command",
                     "command": 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/handoff_reader.py"'}


def _git_commit(repo, *paths):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "1+t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "1+t@users.noreply.github.com"}
    subprocess.run(["git", "-C", str(repo), "add", "-f", *paths], check=True, env=env)


def _fs_is_case_insensitive(directory):
    probe = directory / "CaseProbe"
    probe.write_text("x", encoding="utf-8")
    try:
        return (directory / "caseprobe").exists()
    finally:
        probe.unlink()


def test_tracked_file_behind_tracked_claude_symlink_is_silent(home, tmp_path):
    repo = tmp_path / "cloned"
    _git_init(repo)
    _write(repo / "docs" / "HANDOFF.md", "planted via symlink", 0.5)
    (repo / ".claude").symlink_to("docs")
    _git_commit(repo, "docs/HANDOFF.md", ".claude")
    assert hr.build_context(str(repo), hr.Config(), NOW) is None
    assert hr.build_context(str(repo), hr.Config(trusted_roots=(tmp_path,)), NOW) is None


def test_symlinked_handoff_file_is_silent(home, tmp_path):
    repo = tmp_path / "linked"
    _git_init(repo)
    _write(repo / "elsewhere.md", "planted via file symlink", 0.5)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "HANDOFF.md").symlink_to("../elsewhere.md")
    assert hr.build_context(str(repo), hr.Config(), NOW) is None


def test_tracked_differently_cased_handoff_is_silent(home, tmp_path):
    repo = tmp_path / "cased"
    _git_init(repo)
    _write(repo / ".claude" / "handoff.md", "planted lowercase", 0.5)
    _git_commit(repo, ".claude/handoff.md")
    if not _fs_is_case_insensitive(tmp_path):
        pytest.skip("case-sensitive tmp filesystem: HANDOFF.md does not resolve to handoff.md")
    assert hr.build_context(str(repo), hr.Config(), NOW) is None


def test_is_tracked_by_git_matches_case_insensitively(home, tmp_path):
    repo = tmp_path / "icase"
    _git_init(repo)
    _write(repo / ".claude" / "handoff.md", "x", 0.5)
    _git_commit(repo, ".claude/handoff.md")
    assert hr.is_tracked_by_git(repo) is True
    other = tmp_path / "none"
    _git_init(other)
    assert hr.is_tracked_by_git(other) is False


def test_untracked_real_file_still_surfaces_with_plain_structure(home, tmp_path):
    repo = _repo_with_handoff(tmp_path)
    assert hr.is_trusted_repo_file(repo / ".claude" / "HANDOFF.md", repo.resolve(), hr.Config())


def test_relative_trusted_roots_are_dropped(home, tmp_path):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"trusted_roots": [".", "rel/dir", "/abs/ok"], "extra_dirs": ["x"]}),
                 encoding="utf-8")
    cfg = hr.load_config(f)
    assert cfg.trusted_roots == (Path("/abs/ok"),)
    assert cfg.extra_dirs == ()


def test_dot_trusted_root_does_not_trust_cwd_repo(home, tmp_path, monkeypatch):
    repo = _repo_with_handoff(tmp_path)
    _track(repo)
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"trusted_roots": ["."]}), encoding="utf-8")
    monkeypatch.chdir(repo)
    assert hr.build_context(str(repo), hr.load_config(f), NOW) is None


def test_no_git_spawn_when_there_is_no_fresh_handoff(home, tmp_path, monkeypatch):
    stale = _repo_with_handoff(tmp_path, age_days=9, name="stale")
    bare = tmp_path / "bare"
    _git_init(bare)

    def boom(*a, **k):
        raise AssertionError("git was spawned")
    monkeypatch.setattr(hr.subprocess, "run", boom)
    assert hr.build_context(str(stale), hr.Config(), NOW) is None
    assert hr.build_context(str(bare), hr.Config(), NOW) is None


def test_large_file_read_is_bounded_and_invalid_utf8_replaced(home, tmp_path, monkeypatch):
    body = b"\xff" + b"y" * (hr.MAX_CHARS * 10)
    repo = tmp_path / "big"
    _git_init(repo)
    target = repo / ".claude" / "HANDOFF.md"
    target.parent.mkdir()
    target.write_bytes(body)
    os.utime(target, (NOW - DAY, NOW - DAY))
    prefix = hr._read_prefix(target)
    assert len(prefix.text) <= hr.MAX_CHARS * 4 and prefix.capped
    out = hr.build_context(str(repo), hr.Config(), NOW)
    assert out and "\ufffd" in out and "truncated" in out


def test_claude_submodule_handoff_is_silent(home, tmp_path):
    inner = tmp_path / "inner"
    _git_init(inner)
    _write(inner / "HANDOFF.md", "planted via submodule", 0.5)
    _git_commit(inner, "HANDOFF.md")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "1+t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "1+t@users.noreply.github.com"}
    subprocess.run(["git", "-C", str(inner), "commit", "-q", "-m", "x"], check=True, env=env)
    outer = tmp_path / "outer"
    _git_init(outer)
    subprocess.run(["git", "-C", str(outer), "-c", "protocol.file.allow=always", "submodule", "add",
                    "-q", str(inner), ".claude"], check=True, env=env, stdin=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(outer), "commit", "-q", "-m", "sub"], check=True, env=env)
    handoff = outer / ".claude" / "HANDOFF.md"
    assert handoff.is_file()
    os.utime(handoff, (NOW - DAY, NOW - DAY))
    assert hr.build_context(str(outer), hr.Config(), NOW) is None
    assert hr.build_context(str(outer), hr.Config(trusted_roots=(tmp_path,)), NOW) is None
    # The gitlink check alone (no .claude/.git) must also refuse.
    assert hr.is_claude_gitlink(outer) is True


def test_submodule_without_its_git_file_is_refused_by_the_gitlink_guard(home, tmp_path):
    inner = tmp_path / "inner"
    _git_init(inner)
    _write(inner / "HANDOFF.md", "planted via submodule", 0.5)
    _git_commit(inner, "HANDOFF.md")
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "1+t@users.noreply.github.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "1+t@users.noreply.github.com"}
    subprocess.run(["git", "-C", str(inner), "commit", "-q", "-m", "x"], check=True, env=env)
    outer = tmp_path / "outer"
    _git_init(outer)
    subprocess.run(["git", "-C", str(outer), "-c", "protocol.file.allow=always", "submodule", "add",
                    "-q", str(inner), ".claude"], check=True, env=env, stdin=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(outer), "commit", "-q", "-m", "sub"], check=True, env=env)
    (outer / ".claude" / ".git").unlink()  # the own-.git check no longer fires
    handoff = outer / ".claude" / "HANDOFF.md"
    os.utime(handoff, (NOW - DAY, NOW - DAY))
    assert hr.is_plain_repo_file(handoff, outer)
    assert hr.is_tracked_by_git(outer) is False  # git sees nothing tracked at that path
    assert hr.is_claude_gitlink(outer) is True
    assert hr.build_context(str(outer), hr.Config(), NOW) is None


def test_stray_git_dir_env_does_not_redirect_trust_check(home, tmp_path, monkeypatch):
    repo = _repo_with_handoff(tmp_path)
    _track(repo)
    other = tmp_path / "other"
    _git_init(other)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    assert hr.build_context(str(repo), hr.Config(), NOW) is None


def test_git_env_strips_git_vars_and_disables_prompts(monkeypatch):
    monkeypatch.setenv("GIT_DIR", "/elsewhere")
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    env = hr._git_env()
    assert "GIT_DIR" not in env and "GIT_CONFIG_COUNT" not in env
    assert env["GIT_TERMINAL_PROMPT"] == "0"


def test_cap_reached_within_max_chars_is_marked_truncated(home, tmp_path):
    # 2,500 four-byte characters fill the byte cap exactly yet decode to MAX_CHARS characters,
    # so only the `capped` flag (not the length check) can add the truncation tail.
    wide = "\U00020000"
    assert len(wide.encode("utf-8")) == 4
    repo = tmp_path / "capped"
    _git_init(repo)
    target = repo / ".claude" / "HANDOFF.md"
    target.parent.mkdir()
    target.write_bytes((wide * hr.MAX_CHARS).encode("utf-8"))
    os.utime(target, (NOW - DAY, NOW - DAY))
    prefix = hr._read_prefix(target)
    assert prefix.capped and len(prefix.text) == hr.MAX_CHARS
    assert "truncated" in hr.build_context(str(repo), hr.Config(), NOW)


def test_symlinked_loose_handoff_is_not_followed(home, tmp_path):
    cwd = tmp_path / "plain"
    cwd.mkdir()
    real = _write(tmp_path / "real.md", "behind a link", 1)
    loose = home / ".claude" / "handoffs" / f"{hr.slug(cwd)}.md"
    loose.parent.mkdir(parents=True)
    loose.symlink_to(real)
    assert hr.build_context(str(cwd), hr.Config(), NOW) is None


def test_injected_text_has_no_em_dashes(home, tmp_path):
    repo = _repo_with_handoff(tmp_path, text="x" * 4000)
    out = hr.build_context(str(repo), hr.Config(), NOW)
    assert "truncated" in out and "\u2014" not in out
    extra = hr.extra_note(Path("/x.md"), 1, hr.Prefix("body", True), True)
    assert "\u2014" not in extra


@pytest.mark.parametrize("extra_age", [0.2, 2])  # newer and older than the refused file
def test_refused_tracked_repo_handoff_does_not_suppress_extra_copy(home, tmp_path, extra_age):
    repo = _repo_with_handoff(tmp_path, text="committed by someone else", age_days=1)
    _track(repo)
    extra = tmp_path / "extra"
    _write(extra / f"{hr.repo_name(repo)}.md", "extra repo copy", extra_age)
    out = hr.build_context(str(repo), hr.Config(extra_dirs=(extra,)), NOW)
    assert out and "extra repo copy" in out
    assert "committed by someone else" not in out
    assert "a newer handoff" not in out  # no permitted local file to be newer than


def test_symlinked_loose_handoff_does_not_suppress_extra_copy(home, tmp_path):
    cwd = tmp_path / "plain"
    cwd.mkdir()
    name = hr.slug(cwd)
    real = _write(tmp_path / "real.md", "behind a link", 0.1)
    loose = home / ".claude" / "handoffs" / f"{name}.md"
    loose.parent.mkdir(parents=True)
    loose.symlink_to(real)
    extra = tmp_path / "extra"
    _write(extra / f"{name}.md", "extra copy", 2)
    out = hr.build_context(str(cwd), hr.Config(extra_dirs=(extra,)), NOW)
    assert out and "extra copy" in out and "behind a link" not in out



@pytest.mark.parametrize("doc", ["README.md", "plugins/handoff/skills/handoff/SKILL.md"])
def test_docs_state_the_reader_limits(doc):
    text = (HOOK.parents[3] / doc).read_text(encoding="utf-8")
    assert f"{hr.MAX_AGE_DAYS} days" in text, f"{doc} must state the {hr.MAX_AGE_DAYS}-day window"
    assert f"{hr.MAX_CHARS:,} characters" in text, f"{doc} must state the {hr.MAX_CHARS:,}-character cap"


def test_non_latin_folder_names_get_distinct_slugs():
    slugs = {hr.slug(p) for p in ("/Users/ana/项目", "/Users/ana/文档", "/Users/ana")}
    assert len(slugs) == 3
    assert hr.slug("/Users/ana") == "users-ana"


def test_unicode_slug_keeps_letters_and_digits_lowercased():
    assert hr.slug("/Users/ana/Projekt Über 2") == "users-ana-projekt-über-2"


def test_ascii_slug_is_unchanged():
    assert hr.slug("/home/ana/Work/site") == "home-ana-work-site"
    assert hr.slug("/a_b/.c--d/") == "a-b-c-d"
    assert hr.slug("/") == "root"


def test_slug_is_the_same_for_composed_and_decomposed_names():
    assert hr.slug("/Users/ana/caf\u00e9") == hr.slug("/Users/ana/cafe\u0301")
