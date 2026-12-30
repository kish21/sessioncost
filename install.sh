#!/bin/sh
# SessionCost installer for macOS and Linux:
# Recommended (no remote script execution):
#   python3 -m pip install sessioncost==1.2.12 && python3 -m sessioncost setup
#   uv tool install sessioncost==1.2.12 && sessioncost setup
# Corporate / zero-network mode: pass `--offline` (or set `SESSIONCOST_OFFLINE=1`).
# First-time install only. To update an existing install, run `sessioncost update` (or `/sessioncost update` in a chat) — do not re-run the installer.
set -e
# any step that fails ends with one plain line, so a failed install never ends on a tool's message alone
trap 'code=$?; [ "$code" -ne 0 ] && echo "SessionCost was not installed or not set up: see the message above." >&2' EXIT
VERSION="${SESSIONCOST_VERSION:-1.2.12}"
SRC="${SESSIONCOST_SOURCE:-sessioncost==${VERSION}}"
OFFLINE=""
for arg in "$@"; do
  if [ "$arg" = "--offline" ]; then
    OFFLINE="--offline"
  fi
done
case "$(printf '%s' "${SESSIONCOST_OFFLINE:-}" | tr '[:upper:]' '[:lower:]')" in
  1|true|yes|on) OFFLINE="--offline" ;;
esac

if command -v uv >/dev/null 2>&1; then
  echo "Installing SessionCost ($SRC) with uv..."
  uv tool install --quiet $OFFLINE --reinstall --python ">=3.10" "$SRC"
  "$(uv tool dir --bin)/sessioncost" setup $OFFLINE
  exit 0
fi

if command -v python3 >/dev/null 2>&1; then
  echo "Installing SessionCost ($SRC) with pip..."
  python3 -m pip install --user ${OFFLINE:+--no-index --disable-pip-version-check} "$SRC"
  python3 -m sessioncost setup $OFFLINE
  exit 0
fi

trap - EXIT
echo "SessionCost was not installed: neither uv nor Python 3.10+ was found. Install uv (e.g. 'brew install uv' or https://docs.astral.sh/uv/) or Python 3.10+, then run 'python3 -m pip install sessioncost==${VERSION}' and 'python3 -m sessioncost setup'." >&2
exit 1
