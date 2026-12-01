# Jovian-6

A circuit-modelled six-voice analog polysynth for the Akai MPC, after the Roland Jupiter-6 (not affiliated with Roland). Built on the
MPC Plugin SDK 1.1 with the Lemus circuit-solving method: the voice board from the service notes (CEM3340 VCOs, BA662 mixer, the IR3109
two-section multimode VCF, CEM3360 VCA), SOLO / UNISON / SOLO UNISON / POLY-1 / POLY-2, HOLD, arpeggio (free or tempo-synced), glide, bender
and LFO-2 on the mod wheel. 40 factory presets, 32 user presets (SAVE / DELETE on every page, with an on-screen naming keyboard).
Skin rendered in Blender from the panel photos. Status: offline-tested only, see docs/NOTES.md. AGPL-3.0-only (engine parts derive from Lemus).

    ./build-sdk.sh test      # build (arm32, arm64, native) and run the SDK host simulator
    ./build-sdk.sh beta      # "Jovian-6 Beta" identity, installs next to the release
    python3 tools/make_tui.py [--preview]   # skin; Blender via the analogspice-blender Docker image
