#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "macOS only."; exit 1; }
[[ -x .venv/bin/python ]] || { echo "Run Setup.command first."; exit 1; }
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
exec .venv/bin/python XResora.py "$@"
