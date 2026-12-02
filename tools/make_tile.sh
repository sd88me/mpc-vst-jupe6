#!/usr/bin/env bash
# The Sounds mode tile (270x110) and Track Edit icon (64x64) in browser_images/, drawn by the SDK's tools/make_tile.py over the VCO page.
# The name is set in Big Shoulders Display Black (tools/fonts, OFL); the build copies browser_images/ into Plugin Skins/.
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
SDK="${MPC_SDK:-$HOME/mpc-plugin-builder-sdk-next}"
python3 "$SDK/tools/make_tile.py" "$here" --name "JUPE-6" --font "$here/tools/fonts/BigShouldersDisplay-Black.ttf" \
  --background "$here/skins/vco.png" --focus 0.62,0.5 --zoom 2.4 --dim 0.12 --blur 0.4 --out "$here/browser_images"
