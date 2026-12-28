#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -s)" == Darwin ]] || { echo "macOS only."; exit 1; }
DEST="${XRESORA_ENGINE_DIR:-$HOME/Library/Application Support/XResora IO/engine}"
if [[ -x "$DEST/realesrgan-ncnn-vulkan" && -f "$DEST/models/realesrgan-x4plus.bin" ]]; then
  echo "Engine already present: $DEST"; file "$DEST/realesrgan-ncnn-vulkan"; exit 0
fi
[[ ! -e "$DEST" ]] || { echo "Incomplete runtime: $DEST. Back it up or set XRESORA_ENGINE_DIR to a fresh folder."; exit 1; }
WORK="$(mktemp -d "${TMPDIR:-/tmp}/xresora-engine.XXXXXX")"
trap 'if [[ -n "$WORK" && -d "$WORK" ]]; then rm -rf -- "$WORK"; fi' EXIT
URL="https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesrgan-ncnn-vulkan-20220424-macos.zip"
/usr/bin/curl --fail --location --retry 2 --proto '=https' "$URL" --output "$WORK/runtime.zip"
/usr/bin/ditto -x -k "$WORK/runtime.zip" "$WORK/unpacked"
BIN="$(find "$WORK/unpacked" -type f -name realesrgan-ncnn-vulkan -print -quit)"
[[ -n "$BIN" && -f "$(dirname "$BIN")/models/realesrgan-x4plus.bin" ]] || { echo "Archive structure not recognized."; exit 1; }
BASE="$(dirname "$BIN")"; STAGE="$WORK/engine"
mkdir -p "$STAGE"
cp -p "$BIN" "$STAGE/realesrgan-ncnn-vulkan"
cp -pR "$BASE/models" "$STAGE/models"
for entry in "$BASE"/*.dylib "$BASE"/*.so "$BASE"/LICENSE* "$BASE"/README* "$BASE"/NOTICE* "$BASE"/lib; do
  if [[ -e "$entry" ]]; then cp -pR "$entry" "$STAGE/"; fi
done
chmod +x "$STAGE/realesrgan-ncnn-vulkan"
mkdir -p "$STAGE/licenses"
for repo in Real-ESRGAN Real-ESRGAN-ncnn-vulkan; do
  /usr/bin/curl --fail --location --proto '=https' "https://raw.githubusercontent.com/xinntao/$repo/master/LICENSE" --output "$STAGE/licenses/$repo-LICENSE.txt"
done
mkdir -p "$(dirname "$DEST")"
mv "$STAGE" "$DEST"
echo "Installed: $DEST"
file "$DEST/realesrgan-ncnn-vulkan"
echo "XResora tests a real image before enabling AI."
