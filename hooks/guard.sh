#!/usr/bin/env bash
# SessionCost guard launcher for Claude Code hooks. Turned off: on a tool step it exits at once, before starting Python,
# so a chat without the guard pays almost nothing per step. On (the default): it finds a Python 3.10+ once, remembers it, and runs
# guard.py with the hook's JSON on stdin; no Python on the PATH: the one uv manages. None at all: it passes (the
# guard cannot run) and says so on stderr.
# Stop (once per answer) also starts Python while reports after each answer are on (the default; `sessioncost auto off`).
# Unless `sessioncost fix auto off`, all but a failed step and the chat's end start it too: the to-do list after each answer,
# and the token tips on each step (a whole read of a big file, a good moment for a new chat).
# This runs at every step, and on Windows each program it starts, and each $( ), costs 20 to 100 ms: what bash can do itself
# (cd, read, [[ ]]) is used up to the last line. tests/test_hook_speed.py counts what it starts.
unset CDPATH
G="${SESSIONCOST_GUARD_DIR:-$HOME/.sessioncost/guard}"
W="$PWD"; WP="$W"                                # the folder the hook runs in (the project), and its real place
cd -P . 2>/dev/null && WP="$PWD"; cd "$W" 2>/dev/null
# _at <folder>: its name as bash writes it (C:/x = /c/x) in L, its real place (links followed) in R; fails when it is not there
_at() {
  L=""; R=""
  cd "$1" 2>/dev/null || return 1
  L="$PWD"; cd -P . 2>/dev/null && R="$PWD"
  cd "$W" 2>/dev/null; return 0
}
# a guard folder set by the project (relative, or inside this folder) could switch the guard off: use your own
if [ -n "$SESSIONCOST_GUARD_DIR" ]; then
  case "$G" in /*|[A-Za-z]:[\\/]*) ;; *) G="$HOME/.sessioncost/guard";; esac
  # .. in it: a folder that is not there yet has no real place to compare, so it is never used
  case "$G" in */..|*/../*|*\\..|*\\..\\*|*\\../*|*/..\\*) G="$HOME/.sessioncost/guard";; esac
  # its real place: x/../repo/.g is inside the project too. Not there yet: cygpath names it, where there is one
  _at "$G" || { R="$G"; case "$G" in [A-Za-z]:*) command -v cygpath >/dev/null 2>&1 && R="$(cygpath -u "$G")";; esac; }
  case "$R/" in "$WP"/*|"$W"/*) G="$HOME/.sessioncost/guard";; esac
fi
CFG=""
[ -f "$G/config.json" ] && while IFS= read -r l || [ -n "$l" ]; do CFG="$CFG$l "; done < "$G/config.json"
_has() { local re="\"$1\"[[:space:]]*:[[:space:]]*$2"; [[ $CFG =~ $re ]]; }
_off() { _has "$1" false; }
_chats() { local f; for f in "$G"/*.state.json; do [ -e "$f" ] && return 0; done; return 1; }
# a new chat and each message of yours always go on: "turn the guard on" and the settings are answered there
case "$1" in session-start|prompt) ;; *)
  [ -f "$G/pending.json" ] || _chats || ! _off on || { [ "$1" = stop ] && ! _off auto; } || \
    { case "$1" in pre|post|stop) ! _off fix_auto;; *) false;; esac; } || exit 0;;
esac
S="${BASH_SOURCE[0]}"
case "$S" in */*) ;; *\\*) S="${S//\\//}";; *) S="./$S";; esac
_at "${S%/*}/.."; ROOT="$L"
# _cannot <for the log> <for the agent> <event>: no check is possible; with fail-closed on, a tool step is stopped
_cannot() {
  echo "SessionCost guard: $1, so it cannot check this step" >&2
  if [ "$3" = pre ] && _has fail_closed true; then
    printf '%s' "{\"hookSpecificOutput\": {\"hookEventName\": \"PreToolUse\", \"permissionDecision\": \"deny\", \"permissionDecisionReason\": \"SessionCost guard $2, so it could not check this step, and fail-closed is on. Tell the user.\"}}"
  fi
  exit 0
}
PY=""
[ -f "$G/python" ] && IFS= read -r PY < "$G/python"
# never one inside the project (or a .. path); its folder's real place too: on macOS /var is also /private/var
_in() {
  D="$1"
  case "$OSTYPE" in msys*|cygwin*) D="${D//\\//}";; esac
  case "$D" in "$W"/*|./*|../*|*/../*) return 0;; esac
  _at "${D%/*}/" || return 1
  case "$L/" in "$W"/*) return 0;; esac
  case "$R/" in "$WP"/*) return 0;; esac
  return 1
}
# a bare name (older versions kept one) is whatever the PATH holds here: its place is looked at too
case "$PY" in */*|*\\*) ;; *) PY="$(type -P "$PY" 2>/dev/null)";; esac
[ -n "$PY" ] && _in "$PY" && PY=""
if [ -z "$PY" ] || ! command -v "$PY" >/dev/null 2>&1; then
  PY=""
  for n in python3 python py; do
    # every one on the PATH, not only the first: a Mac's own python3 is often older than 3.10 and comes before a newer one
    PY="$(type -ap "$n" 2>/dev/null | while IFS= read -r f; do
      _in "$f" && continue
      "$f" -E -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1 </dev/null && { printf '%s' "$f"; break; }
    done)"
    [ -n "$PY" ] && break
  done
  # no Python on the PATH: the one uv manages (/sessioncost or /liveguard fetched it on a computer without Python)
  if [ -z "$PY" ]; then
    # as for Python: never a uv inside the project, the next one on the PATH instead
    PY="$({ type -ap uv 2>/dev/null; printf '%s\n' "$HOME/.local/bin/uv" "$HOME/.local/bin/uv.exe"; } | while IFS= read -r u; do
      _in "$u" && continue
      p="$("$u" python find --no-project ">=3.10" 2>/dev/null </dev/null)" && [ -n "$p" ] && ! _in "$p" && { printf '%s' "$p"; break; }
    done)"
  fi
  [ -z "$PY" ] && _cannot "no Python 3.10+ found" "found no Python 3.10 or newer" "$1"
  mkdir -p "$G" && printf '%s' "$PY" > "$G/python"
fi
# -E: a PYTHONPATH cannot put another module in front of Python's own. -S: the guard needs only Python's own library; add-ons that load at every Python start (one seen: 2 s) are skipped
"$PY" -E -S "$ROOT/guard.py" hook "$@" && exit 0
# the guard itself always ends with 0: this Python is broken (an upgrade took it away). Look for another at the next step
rm -f "$G/python"
_cannot "Python did not work" "could not run Python" "$1"
