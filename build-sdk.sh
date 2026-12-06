#!/usr/bin/env bash
# Build Jupe-6 with the MPC Plugin SDK: native test build + arm32 + arm64, into build/sd88me - VST - Jupe-6/.
#   ./build-sdk.sh          build
#   ./build-sdk.sh test     build, check params.lock, run the SDK's host simulator test
#   ./build-sdk.sh beta     a "Jupe-6 Beta" (uid Jv6B) build that installs next to the release
# MPC_SDK: the SDK checkout (default: mpc-vst-plugins' vendored copy).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
SDK="${MPC_SDK:-$HOME/mpc-plugin-builder-sdk-next}"   # the MPC Plugin SDK (needs the build with MPC preset files, Presets/*.xpl)
[ -f "$SDK/tools/build.py" ] || { echo "need the SDK (MPC_SDK)" >&2; exit 1; }
# params.lock: the parameter ids in Jovian6Plugin.cpp's order, frozen (append only).
python3 - "$here" <<'PY'
import re, sys
src = open(sys.argv[1] + "/src/Jovian6Plugin.cpp").read()
ids = re.findall(r'(?:slider|Param|onOff)\("([a-z0-9_]+)"', src)
# the naming keyboard's keys are made in a loop from kKbChars: kb_<char> (kb_dash), then the five named keys
chars = re.search(r'kKbChars\[\] = "([^"]+)"', src)
if chars and "kb_open" in ids:
    at = ids.index("kb_open") + 1
    ids[at:at] = [("kb_dash" if c == "-" else "kb_" + c.lower()) for c in chars.group(1)] + \
                 ["kb_space", "kb_bksp", "kb_shift", "kb_cancel", "kb_save"]
lock = [l for l in open(sys.argv[1] + "/params.lock").read().split("\n") if l.strip() and not l.startswith("#")]
if ids[:len(lock)] != lock:
    sys.exit("params.lock: the parameter order changed (append only)\n  lock: %s\n  src:  %s" % (lock, ids))
if len(ids) > len(lock):
    sys.exit("params.lock: new parameters %s: append them to params.lock" % ids[len(lock):])
PY
python3 "$here/tools/gen_presets.py"
python3 "$here/tools/gen_xpl_presets.py"      # presets/presets.json -> Presets/*.xpl at build
# The skin is redrawn when its fonts are here; they are not in the repository (tools/fonts/FONTS.md), so without them the
# committed skins/ are used as they are.
if [ -f "$here/tools/make_tui.py" ] && [ -z "${NO_SKIN:-}" ]; then
  python3 "$here/tools/make_tui.py"
fi
if [ "${1:-}" = beta ]; then
  stage="$here/build/beta-project"; rm -rf "$stage"; mkdir -p "$stage"
  ln -s "$here/src" "$stage/src"; [ -d "$here/skins" ] && ln -s "$here/skins" "$stage/skins"
  ln -s "$here/presets" "$stage/presets"
  [ -d "$here/browser_images" ] && ln -s "$here/browser_images" "$stage/browser_images"
  python3 - "$here/plugin.json" "$stage/plugin.json" <<'PY'
import json, sys
m = json.load(open(sys.argv[1]))
m.update(name="Jupe-6 Beta", uid="Jv6B", file32="VST/jovian6beta-arm32.so", file64="VST/jovian6beta-arm64.so")
json.dump(m, open(sys.argv[2], "w"), indent=2)
PY
  python3 "$SDK/tools/build.py" "$stage" --no-ui --define 'JOV6_NAME="Jupe-6 Beta"' --define "JOV6_UID='J','v','6','B'"
  exit
fi
python3 "$SDK/tools/build.py" "$here" --no-ui
# the licence texts ship with the binaries (AGPL; the SDK framework compiled into them is MIT)
cp "$here/LICENSE" "$here/build/sd88me - VST - Jupe-6/LICENSE"
cp "$SDK/LICENSE" "$here/build/sd88me - VST - Jupe-6/LICENSE-MPC-SDK.txt"
if [ "${1:-}" = test ]; then
  "$SDK/.sdk-tools/host_sim" "$here/build/native/jupe-6.so" test --notes 48,55,60 --wav "$here/build/test.wav"
fi
