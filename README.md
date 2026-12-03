# Jupe-6

A circuit-modelled six-voice analog polysynth for the Akai MPC, after the Roland Jupiter-6 (not affiliated with Roland). Built on the
MPC Plugin SDK 1.1 with the Lemus circuit-solving method: the voice board from the service notes (CEM3340 VCOs, BA662 mixer, the IR3109
two-section multimode VCF, CEM3360 VCA), SOLO / UNISON / SOLO UNISON / POLY-1 / POLY-2, HOLD, arpeggio (free or tempo-synced), glide, bender
and LFO-2 on the mod wheel. 40 factory presets, 32 user presets (SAVE / DELETE on every page, with an on-screen naming keyboard).
Skin rendered in Blender from the panel photos. Status: offline-tested only, see docs/NOTES.md. AGPL-3.0-only (engine parts derive from Lemus).

    ./build-sdk.sh test      # build (arm32, arm64, native) and run the SDK host simulator
    ./build-sdk.sh beta      # "Jupe-6 Beta" identity, installs next to the release
    python3 tools/make_tui.py [--preview]   # skin; Blender via the analogspice-blender Docker image


## Presets

- **Factory bank:** 40 sounds in ten folders (Brass, Strings, Pads, Keys, Bells, Bass, Leads, Filters, Arpeggios, FX), as MPC preset
  files in `Presets/` (made from `presets/presets.json` by the SDK build; `tools/gen_xpl_presets.py` writes that file from
  `tools/presets/jovian6_factory.json`).
- **User presets:** SAVE (header) opens the naming keyboard and writes `<drive>/MPC Documents/Plugin Presets/Instruments/<plugin folder>/<name>.xpl`,
  the file the MPC's own save icon writes. The plugin copies each one into its own `Presets/` as `100-User-<name>.xpl` so the PRESET
  picker lists them in a "User" folder (the picker reads `Presets/` when the plugin loads: a new preset shows after the plugin is
  next loaded). DELETE removes the preset this plugin saved last; delete others in the MPC's browser.
- **Installing:** use the SDK's `mpc_remote.py` / `mpc_local.py` (they fill each preset's library path). A plain folder copy also
  works: at load the plugin replaces the `@LIBRARY@` placeholder in its own preset files with its library's real path, and the picker
  shows them from the next load.
- **Controls worth knowing:** the LFO-2 trigger acts while it is held; the bender springs back to the middle when released (letting
  go at the very end of its travel cannot be told apart from reaching it, so a full-left bend cannot be held).
