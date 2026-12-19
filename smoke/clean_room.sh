#!/usr/bin/env bash
# Clean-room smoke test for the claude-toolkit marketplace.
# Runs every claude invocation with HOME pointed at a throwaway directory, so the
# caller's real ~/.claude and ~/.claude.json are never read or written.
# See smoke/README.md for authentication and what each assertion does.
set -euo pipefail

MARKETPLACE_NAME="claude-toolkit"
PLUGINS=(handoff model-routing taking-notes humanizer)

usage() {
  cat <<'USAGE'
Usage: clean_room.sh (--marketplace <owner/repo> | --local <path>) [options]

  --marketplace SLUG   add the marketplace from GitHub (owner/repo)
  --local PATH         add the marketplace from a local clone (dry run before going public)
  --no-session         skip the assertions that need a model session (reported as SKIP)
  --expect-no-uv       expect uv to be absent and assert humanizer's documented failure
  --home DIR           use DIR as the clean HOME instead of a fresh temp dir (kept on exit)
  -h, --help           show this help
USAGE
}

SOURCE=""
SOURCE_KIND=""
NO_SESSION=0
EXPECT_NO_UV=0
CUSTOM_HOME=""

while [ $# -gt 0 ]; do
  case "$1" in
    --marketplace)  SOURCE="${2:?--marketplace needs a value}"; SOURCE_KIND="github"; shift 2 ;;
    --local)        SOURCE="${2:?--local needs a value}"; SOURCE_KIND="local"; shift 2 ;;
    --no-session)   NO_SESSION=1; shift ;;
    --expect-no-uv) EXPECT_NO_UV=1; shift ;;
    --home)         CUSTOM_HOME="${2:?--home needs a value}"; shift 2 ;;
    -h|--help)      usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [ -z "$SOURCE" ]; then usage >&2; exit 2; fi
for tool in claude python3 git; do
  if ! command -v "$tool" >/dev/null 2>&1; then echo "$tool not found on PATH" >&2; exit 2; fi
done

if [ "$SOURCE_KIND" = "local" ]; then
  SOURCE="$(cd "$SOURCE" && pwd -P)"
fi

REAL_HOME="$(cd "$HOME" && pwd -P)"
WORK="$(cd "$(mktemp -d)" && pwd -P)"
if [ -n "$CUSTOM_HOME" ]; then
  mkdir -p "$CUSTOM_HOME"
  CLEAN_HOME="$(cd "$CUSTOM_HOME" && pwd -P)"
  if [ "$CLEAN_HOME" = "$REAL_HOME" ]; then
    echo "refusing to use the real HOME as the clean room" >&2; exit 2
  fi
  OWN_HOME=0
else
  CLEAN_HOME="$(cd "$(mktemp -d)" && pwd -P)"
  OWN_HOME=1
fi

cleanup() {
  rm -rf "${WORK:?}"
  if [ "$OWN_HOME" = 1 ]; then rm -rf "${CLEAN_HOME:?}"; fi
}
trap cleanup EXIT

export HOME="$CLEAN_HOME"
# Credentials are captured, then removed from the environment; only the `claude -p` calls get them.
SAVED_API_KEY="${ANTHROPIC_API_KEY:-}"
SAVED_OAUTH_TOKEN="${CLAUDE_CODE_OAUTH_TOKEN:-}"
unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME CLAUDE_CONFIG_DIR CLAUDE_HANDOFF_CONFIG CLAUDE_HANDOFF_READER_OFF
unset GH_TOKEN GITHUB_TOKEN SSH_AUTH_SOCK ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN
for scrub_var in $(compgen -e); do
  case "$scrub_var" in GIT_*|UV_*) unset "$scrub_var" ;; esac
done
export GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 CLAUDE_CODE_PLUGIN_PREFER_HTTPS=1
AUTH_ENV=()
if [ -n "$SAVED_API_KEY" ]; then AUTH_ENV+=("ANTHROPIC_API_KEY=$SAVED_API_KEY"); fi
if [ -n "$SAVED_OAUTH_TOKEN" ]; then AUTH_ENV+=("CLAUDE_CODE_OAUTH_TOKEN=$SAVED_OAUTH_TOKEN"); fi
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
OUT="$WORK/out"
mkdir -p "$OUT"

FAILS=0
SKIPS=0
pass() { echo "PASS $1"; }
skip() { echo "SKIP $1${2:+ ($2)}"; SKIPS=$((SKIPS + 1)); }
fail() { echo "FAIL $1${2:+ ($2)}"; FAILS=$((FAILS + 1)); }
tail_of() { tail -n 5 "$1" 2>/dev/null | sed 's/^/     | /' || true; }

# run LOGFILE CMD...: run quietly, return the command's status
run() { local log="$1"; shift; "$@" >"$log" 2>&1; }

# Same rule as slug() in handoff_reader.py: Unicode letters and digits stay, other runs become "-".
slug_of() {
  python3 -c 'import re, sys, unicodedata
text = unicodedata.normalize("NFC", sys.argv[1])
print(re.sub(r"[\W_]+", "-", text).strip("-").lower() or "root")' "$1"
}

# ---------- marketplace and install ----------

test_marketplace_add() {
  local name="marketplace-add ($SOURCE_KIND)"
  if run "$OUT/add.log" claude plugin marketplace add "$SOURCE" --json; then
    pass "$name"
  else
    fail "$name" "claude plugin marketplace add exited non-zero"; tail_of "$OUT/add.log"
    return 1
  fi
}

test_installs() {
  local plugin
  for plugin in "${PLUGINS[@]}"; do
    if run "$OUT/install-$plugin.log" claude plugin install "$plugin@$MARKETPLACE_NAME" --yes; then
      pass "install $plugin"
    else
      fail "install $plugin" "install exited non-zero"; tail_of "$OUT/install-$plugin.log"
    fi
  done
}

# Prints "<id>	<installPath>" per installed plugin; installPath may be empty.
list_json() {
  claude plugin list --json 2>/dev/null | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except ValueError:
    sys.exit(1)
for p in data:
    print("%s\t%s" % (p.get("id", ""), p.get("installPath", "")))
'
}

test_plugin_list() {
  local listing plugin
  if ! listing="$(list_json)"; then
    fail "plugin-list" "claude plugin list --json did not return JSON"; return 0
  fi
  printf '%s\n' "$listing" >"$OUT/list.tsv"
  for plugin in "${PLUGINS[@]}"; do
    if grep -qx "$plugin@$MARKETPLACE_NAME" < <(cut -f1 <<<"$listing"); then
      pass "plugin-list shows $plugin"
    else
      fail "plugin-list shows $plugin" "$plugin@$MARKETPLACE_NAME not in claude plugin list"
    fi
  done
}

# ---------- handoff hook (no model needed) ----------

plugin_root() {
  # installPath from the list, else the newest cache dir for the plugin
  local path
  path="$(grep -F "$1@$MARKETPLACE_NAME" "$OUT/list.tsv" 2>/dev/null | cut -f2 | head -n1 || true)"
  if [ -z "$path" ] || [ ! -d "$path" ]; then
    # shellcheck disable=SC2012
    path="$(ls -dt "$HOME/.claude/plugins/cache/$MARKETPLACE_NAME/$1"/*/ 2>/dev/null | head -n1 || true)"
  fi
  printf '%s' "${path%/}"
}

# hook_output ROOT CWD: runs the plugin's own SessionStart command with a SessionStart event on stdin
hook_output() {
  local root="$1" cwd="$2" cmd
  cmd="$(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print(d["hooks"]["SessionStart"][0]["hooks"][0]["command"])
' "$root/hooks/hooks.json")" || return 1
  printf '{"hook_event_name":"SessionStart","source":"startup","cwd":"%s"}' "$cwd" |
    CLAUDE_PLUGIN_ROOT="$root" bash -c "$cmd"
}

# git_commit_handoff REPO MARKER: init a repo and commit .claude/HANDOFF.md; non-zero on any step failing
git_commit_handoff() {
  local repo="$1" marker="$2"
  git -C "$repo" init -q &&
    mkdir -p "$repo/.claude" &&
    printf '# Handoff\n\nNext action: %s\n' "$marker" >"$repo/.claude/HANDOFF.md" &&
    git -C "$repo" add -f .claude/HANDOFF.md &&
    git -C "$repo" -c user.name=smoke -c user.email=smoke -c commit.gpgsign=false commit -q -m "add handoff"
}

test_handoff_hook() {
  local root marker cwd out repo
  root="$(plugin_root handoff)"
  if [ -z "$root" ] || [ ! -f "$root/hooks/hooks.json" ]; then
    fail "handoff-seeded-surfaces" "handoff plugin root not found"
    fail "handoff-committed-not-surfaced" "handoff plugin root not found"
    return 0
  fi
  marker="SMOKE-MARKER-$$-$RANDOM"

  # 1. a seeded loose handoff for a temp cwd must surface
  cwd="$(mkdir -p "$WORK/seeded" && cd "$WORK/seeded" && pwd -P)"
  mkdir -p "$HOME/.claude/handoffs"
  printf '# Handoff\n\nNext action: %s\n' "$marker" >"$HOME/.claude/handoffs/$(slug_of "$cwd").md"
  if out="$(hook_output "$root" "$cwd" 2>"$OUT/hook1.err")" && grep -qF "$marker" <<<"$out"; then
    pass "handoff-seeded-surfaces"
  else
    fail "handoff-seeded-surfaces" "marker missing from hook output"; tail_of "$OUT/hook1.err"
  fi

  # 2. a handoff committed in a repo must NOT surface (it arrived with a clone, not from the user)
  repo="$(mkdir -p "$WORK/repo" && cd "$WORK/repo" && pwd -P)"
  if ! git_commit_handoff "$repo" "$marker" 2>"$OUT/git-setup.err"; then
    fail "handoff-committed-not-surfaced" "git setup failed"; tail_of "$OUT/git-setup.err"
    return 0
  fi
  out="$(hook_output "$root" "$repo" 2>/dev/null || true)"
  if grep -qF "$marker" <<<"$out"; then
    fail "handoff-committed-not-surfaced" "tracked HANDOFF.md was surfaced"
    return 0
  fi
  # control: the same file untracked must surface, so silence above is not a broken hook
  if ! git -C "$repo" rm -q --cached .claude/HANDOFF.md 2>"$OUT/git-setup.err"; then
    fail "handoff-committed-not-surfaced" "git rm --cached failed"; tail_of "$OUT/git-setup.err"
    return 0
  fi
  out="$(hook_output "$root" "$repo" 2>/dev/null || true)"
  if grep -qF "$marker" <<<"$out"; then
    pass "handoff-committed-not-surfaced"
  else
    fail "handoff-committed-not-surfaced" "control failed: the untracked copy did not surface either, so the hook is not working"
  fi
}

# ---------- humanizer (MCP server run through uv) ----------

# `claude mcp list` prints one line per server. A plugin's server is named
# `plugin:<plugin>:<server>: <command> - <status>`, for example
# `plugin:humanizer:humanizer: uvx --python 3.12 --from git+... - ✘ Failed to connect`. Only the line that starts
# with `plugin:humanizer:` is judged, so a claude.ai connector or any other server whose name or
# path mentions humanizer or "connected" cannot affect the result.
# Both forms were observed, the success form with the real humanizer plugin: a healthy server ends in
# `- <symbol> Connected`.
# Plugin servers are not started ("Not checked") in an untrusted folder, so the temp working
# directory is marked trusted in the clean HOME's own ~/.claude.json (never the caller's).
trust_dir() {
  python3 - "$HOME/.claude.json" "$1" <<'PY'
import json, os, sys
path, folder = sys.argv[1], sys.argv[2]
try:
    data = json.load(open(path))
except (OSError, ValueError):
    data = {}
projects = dict(data.get("projects", {}))
projects[folder] = {**projects.get(folder, {}), "hasTrustDialogAccepted": True}
json.dump({**data, "projects": projects}, open(path, "w"))
PY
}

mcp_humanizer_line() {
  trust_dir "$WORK"
  (cd "$WORK" && claude mcp list 2>&1) | grep -E '^plugin:humanizer:' | head -n1 || true
}

line_is_connected() { grep -qE ' - [^ ]+ Connected$' <<<"$1"; }
line_is_failed() { grep -qE ' - [^ ]+ Failed' <<<"$1"; }

test_humanizer_connection() {
  local line
  if [ "$EXPECT_NO_UV" = 1 ]; then
    if command -v uv >/dev/null 2>&1; then
      fail "humanizer-uv-absent" "uv is on PATH; run in the no-uv container or with a PATH that lacks uv"
      return 0
    fi
    pass "humanizer-uv-absent"
    line="$(mcp_humanizer_line)"
    if [ -z "$line" ]; then
      fail "humanizer-fails-without-uv" "no plugin:humanizer: entry in claude mcp list"
    elif line_is_failed "$line"; then
      pass "humanizer-fails-without-uv"
    else
      fail "humanizer-fails-without-uv" "entry does not show a failure: $line"
    fi
    return 0
  fi

  if ! command -v uv >/dev/null 2>&1; then
    fail "humanizer-uv-present" "uv not on PATH (use --expect-no-uv to assert the failure path)"
    return 0
  fi
  pass "humanizer-uv-present"
  line="$(mcp_humanizer_line)"
  if [ -z "$line" ]; then
    fail "humanizer-mcp-connects" "no plugin:humanizer: entry in claude mcp list"
  elif line_is_connected "$line"; then
    pass "humanizer-mcp-connects"
  else
    fail "humanizer-mcp-connects" "$line"
  fi
}

# No model and no auth: spawn the installed plugin's own MCP server and call its check tool.
test_humanizer_check_call() {
  local root result
  root="$(plugin_root humanizer)"
  if [ -z "$root" ] || [ ! -f "$root/.mcp.json" ]; then
    fail "humanizer-check-call" "humanizer plugin root or .mcp.json not found"
    return 0
  fi
  if result="$(python3 "$SCRIPT_DIR/mcp_check.py" "$root" humanizer humanizer_check_text 90 2>&1)"; then
    pass "humanizer-check-call"
  else
    fail "humanizer-check-call" "$result"
  fi
}

# ---------- model-session assertions ----------

session_ready() {
  [ -n "$SAVED_API_KEY" ] || [ -n "$SAVED_OAUTH_TOKEN" ] ||
    claude auth status >/dev/null 2>&1
}

test_session_handoff() {
  local cwd marker out
  cwd="$(mkdir -p "$WORK/session-cwd" && cd "$WORK/session-cwd" && pwd -P)"
  marker="SESSION-MARKER-$$-$RANDOM"
  mkdir -p "$HOME/.claude/handoffs"
  printf '# Handoff\n\nNext action: %s\n' "$marker" >"$HOME/.claude/handoffs/$(slug_of "$cwd").md"
  if out="$(cd "$cwd" && env ${AUTH_ENV[@]+"${AUTH_ENV[@]}"} claude -p "A handoff may have been shown to you at session start. Reply with the token that follows 'Next action:' in it, or NONE." 2>"$OUT/session1.err")" &&
     grep -qF "$marker" <<<"$out"; then
    pass "session-handoff-surfaces"
  else
    fail "session-handoff-surfaces" "model did not repeat the seeded marker"; tail_of "$OUT/session1.err"
  fi
}

# Additional to the no-auth assertions above: the same handoff check through a real model session.
test_sessions() {
  if [ "$NO_SESSION" = 1 ]; then
    skip "session-handoff-surfaces" "--no-session"
    return 0
  fi
  if ! session_ready; then
    fail "session-auth" "no credentials in the clean HOME; see smoke/README.md, or pass --no-session"
    return 0
  fi
  test_session_handoff
}

# ---------- run ----------

echo "clean room: HOME=$HOME source=$SOURCE_KIND:$SOURCE"
if test_marketplace_add; then
  test_installs
  test_plugin_list
  test_handoff_hook
  test_humanizer_connection
  if [ "$EXPECT_NO_UV" = 1 ]; then
    skip "humanizer-check-call" "--expect-no-uv"
  else
    test_humanizer_check_call
  fi
  test_sessions
else
  skip "everything-after-marketplace-add" "marketplace add failed"
fi

if [ "$FAILS" -gt 0 ]; then
  echo "RESULT: $FAILS failed, $SKIPS skipped"
  exit 1
fi
if [ "$SKIPS" -gt 0 ]; then
  echo "RESULT: no failures, but $SKIPS skipped: NOT VERIFIED"
  exit 0
fi
echo "RESULT: all assertions passed, none skipped"
