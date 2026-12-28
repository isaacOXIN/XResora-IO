#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "Build this app on the target Mac."; exit 1; }
[[ -x .venv/bin/python ]] || { echo "Run Setup.command first."; exit 1; }
ARCH="$(uname -m)"
[[ "$ARCH" == arm64 || "$ARCH" == x86_64 ]] || { echo "Unsupported architecture: $ARCH"; exit 1; }
.venv/bin/python -m pip install "pyinstaller>=6,<7"
.venv/bin/python -m PyInstaller --noconfirm --windowed --onedir --name "XResora IO" --target-arch "$ARCH" --osx-bundle-identifier "io.xresora.app" --icon "AI Scale.icns" --add-data "AI Scale.png:." --add-data "AI Scale.ico:." --hidden-import scale_ui XResora.py
echo "Created dist/XResora IO.app for $ARCH. Requires Homebrew FFmpeg and user-installed engine; not notarized."
