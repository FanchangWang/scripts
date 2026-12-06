#!/usr/bin/env bash
# Bash entry point for the Linux local-toolchain skill.
#
# All inventory/probe/generation logic lives in toolchain.py.  This wrapper
# keeps the historical `bash toolchain.sh <command>` interface.
set -uo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"

if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is required to run the Linux toolchain generator." >&2
  exit 2
fi

exec python3 "$SRC/toolchain.py" "$@"
