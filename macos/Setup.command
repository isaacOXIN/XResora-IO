#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "macOS only."; exit 1; }
BREW="$(command -v brew || true)"
if [[ -z "$BREW" ]]; then
  for path in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    if [[ -x "$path" ]]; then BREW="$path"; break; fi
  done
fi
[[ -n "$BREW" ]] || { echo "Install Homebrew from https://brew.sh/ first."; exit 1; }
"$BREW" install ffmpeg python@3.12 python-tk@3.12
PY="$("$BREW" --prefix python@3.12)/bin/python3.12"
"$PY" -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -c "import tkinter, PIL; print('Tk/Pillow ready')"
if ! /bin/bash ./Install-RealESRGAN.command; then
  echo "Optional neural runtime not installed. CPU mode remains available."
fi
echo "Ready. Run Start-XResora.command."
