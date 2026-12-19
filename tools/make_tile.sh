#!/usr/bin/env bash
# SUPERSEDED 2026-12-19: browser_images/ now come from ~/sd88me-tiles (make_tiles.py: wordmark + SD88ME mark and sigil). Running this overwrites them.
# The Sounds mode tile (270x110) and Track Edit icon (64x64) in browser_images/, drawn by the SDK's tools/make_tile.py over the PERFORM page's purple buttons (the full preview render, build/skin-preview/perform.png: `python3 tools/make_tui.py --preview`).
# The name is set in Big Shoulders Display Black (tools/fonts, OFL); the build copies browser_images/ into Plugin Skins/.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
SDK="${MPC_SDK:-$HOME/mpc-plugin-builder-sdk-next}"
python3 "$SDK/tools/make_tile.py" "$here" --name "JUPE-6" --font "$here/tools/fonts/BigShouldersDisplay-Black.ttf" \
  --background "$here/build/skin-preview/perform.png" --focus 0.84,0.45 --zoom 1.9 --dim 0.12 --blur 0.4 --out "$here/browser_images"
