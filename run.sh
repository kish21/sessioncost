#!/bin/sh
# SessionCost launcher for Mac and Linux. It finds a Python 3.10+ (python3, python, the one uv manages), fetches one
# through uv when there is none and uv is installed (into uv's own folder; nothing else changes), then runs SessionCost
# with the arguments given; "run.sh guard ..." runs the guard. One command, so an agent never has to hunt for Python.
# It never downloads an installer and runs it: without Python and uv it says what to install.
ROOT="$(cd "$(dirname "$0")" && pwd)"
LB="$HOME/.local/bin"
ok() { "$1" -S -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >/dev/null 2>&1; }
uvfind() {
  for u in uv "$LB/uv"; do
    p="$("$u" python find --no-project ">=3.10" 2>/dev/null)" && [ -n "$p" ] && { PY="$p"; return 0; }
  done
  return 0
}
case "$SESSIONCOST_OFFLINE" in 1|[Tt][Rr][Uu][Ee]|[Yy][Ee][Ss]|[Oo][Nn]) SESSIONCOST_NO_FETCH=1 ;; esac
PY=""
for p in python3 python; do ok "$p" && { PY="$p"; break; }; done
# the first on the PATH may be too old (a Mac's own python3) with a newer one after it
[ -n "$PY" ] || PY="$(IFS=:; set -f; for d in $PATH; do for p in python3 python; do
  case "$d" in /*) [ -x "$d/$p" ] && ok "$d/$p" && { printf '%s' "$d/$p"; exit; } ;; esac
done; done)"
[ -n "$PY" ] || for f in "$LB"/python3.*; do ok "$f" && { PY="$f"; break; }; done
[ -n "$PY" ] || uvfind
# offline mode saved with `sessioncost guard offline-on`; the variable above, when it is set, decides instead
saved_offline() {
  [ -r "$1" ] || return 1
  (set -f; c=""; while read -r l || [ -n "$l" ]; do for w in $l; do c="$c$w"; done; done <"$1"
   case "$c" in *'"offline":true'*) exit 0 ;; esac; exit 1)
}
if [ -z "$PY" ]; then
  case "$SESSIONCOST_OFFLINE" in 0|[Ff][Aa][Ll][Ss][Ee]|[Nn][Oo]|[Oo][Ff][Ff]) ;; *)
    for d in "$SESSIONCOST_GUARD_DIR" "$HOME/.sessioncost/guard"; do
      [ -n "$d" ] && saved_offline "$d/config.json" && SESSIONCOST_NO_FETCH=1
    done ;;
  esac
fi
HAVE_UV=""
if [ -z "$PY" ]; then command -v uv >/dev/null 2>&1 || [ -x "$LB/uv" ] && HAVE_UV=1; fi
if [ -n "$HAVE_UV" ] && [ -z "$SESSIONCOST_NO_FETCH" ]; then
  echo "SessionCost: no Python 3.10+ on this computer. Fetching one through uv, into its own folder; nothing else changes."
  for u in uv "$LB/uv"; do "$u" python install 3.12 >/dev/null 2>&1 && break; done
  uvfind
  [ -n "$PY" ] && echo "SessionCost: fetched Python 3.12 through uv."
fi
if [ -z "$PY" ]; then
  echo "SessionCost needs Python 3.10 or newer, and none was found here."
  if [ -n "$HAVE_UV" ]; then
    echo "uv is here but did not fetch one (a sandbox or offline mode may block downloads)."
    echo "Agent: ask the user once to allow this same command outside the sandbox, then run it again. Try nothing else."
    echo "If it fails again, the user types this once in Terminal, then asks again:"
    echo "  uv python install 3.12"
  else
    echo "Agent: show the user these lines and stop. Try nothing else, and do not install anything yourself."
    echo "The user installs one of these once, then asks again:"
    echo "  Mac with Homebrew:  brew install python@3.12"
    echo "  Linux:              the python3 package of the system (3.10 or newer)"
    echo "  With uv:            https://docs.astral.sh/uv/getting-started/installation/ and then: uv python install 3.12"
    echo "  Or download it:     https://www.python.org/downloads/"
  fi
  exit 3
fi
# -S: SessionCost needs only Python's own library; add-ons that load at every start can take seconds
exec "$PY" -S "$ROOT/run.py" "$@"
