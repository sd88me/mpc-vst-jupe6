# Jupe-6

A circuit-modelled six-voice analog polysynth for the Akai MPC, after the Roland Jupiter-6. Not affiliated with or endorsed by Roland.

![The PERFORM page](docs/images/perform.png)

## What is in it
- **Voice:** two CEM3340 VCOs (triangle, saw, pulse, square / noise, hard sync both ways, cross modulation), BA662 mixer, the
  two-section IR3109 multimode filter (LPF 24 dB, BPF, HPF) solved per sample as a circuit, CEM3360 VCA.
- **Control:** two envelopes with key follow, LFO-1 with delay, PWM, VCO MOD, portamento / glissando.
- **Performance:** SOLO, UNISON, SOLO UNISON, POLY-1, POLY-2, HOLD, arpeggio (free or tempo-synced), bender with VCO / VCF amounts,
  LFO-2 on the trigger button and the mod wheel.
- **Presets:** 40 factory sounds in ten folders, your own with SAVE / DELETE and an on-screen naming keyboard.
- **Screen:** a native MPC skin rendered from the panel's layout, with Q-Links on every page.

What is modelled from the circuit and what is assumed: [docs/circuit.md](docs/circuit.md). The engine has been checked against ngspice,
not against a real instrument.

| VCO page | VCF page |
|---|---|
| ![LFO, PWM, the two VCOs and the mixer](docs/images/vco.png) | ![The filter, VCA and envelopes](docs/images/vcf.png) |

![The preset naming keyboard](docs/images/keyboard.png)

The images are renders of the skin as it is built (`tools/make_tui.py --preview`), not device photos.

## Requirements
An MPC or Force running an MPC OS that loads SDK plugin folders; the preset browser features need MPC OS 3.11. Tested on an MPC Live III and a Force.
CPU is highest on six sustained voices; QUALITY has HQ (2x oversampling) and ECO. AUTO picks HQ on the newer (64-bit) hardware and ECO
on the older 32-bit units.

Tested devices: [tested.json](tested.json).

## CPU
Engine only (`tests/bench_device.cpp`, 48 kHz, 128-sample blocks, one core, MPC running), 1.0.0, 2026-12-03. Average / worst block as a
share of the block's time; over 100 % means a dropout.

| Workload | Live III HQ | Live III ECO | Force HQ | Force ECO |
|---|---|---|---|---|
| 1 voice | 4 / 10 % | 3 / 10 % | 15-16 / 17-22 % | 10-11 / 17-24 % |
| 6-voice pad | 24 / 31 % | 15 / 21 % | 89-96 / 97-309 % | 56-62 / 72-80 % |
| 6 voices, resonant sweep | 30 / 44 % | 19 / 28 % | 109-124 / 161-205 % | 67-75 / 105-114 % |
| 6 voices, sync + cross mod | 25 / 32 % | 16 / 23 % | 91-101 / 103-137 % | 57-63 / 83-95 % |

The Force ranges are two different cores. On a Force keep QUALITY on AUTO (ECO): six-voice HQ is more than one core can do, and heavy
resonant sweeps can peak over a block even in ECO.

## Install
Download the zip from the [latest release](https://github.com/sd88me/mpc-vst-jupe6/releases/latest).

With the MPC Plugin SDK: `python3 <sdk>/tools/mpc_remote.py <device ip> update "build/sd88me - VST - Jupe-6"`, then restart MPC.
By hand: copy the folder `sd88me - VST - Jupe-6` (or unzip the release) into the drive's `VST2 Plugins` folder and restart MPC. After a
hand copy the factory presets appear in the PRESET picker from the next time the plugin is loaded.

## Presets
- **Factory bank:** MPC preset files in the plugin's `Presets/` folder (Brass, Strings, Pads, Keys, Bells, Bass, Leads, Filters,
  Arpeggios, FX).
- **User presets:** SAVE writes `<drive>/MPC Documents/Plugin Presets/Instruments/<plugin folder>/<name>.xpl`, the same place as the
  MPC's own save icon. The plugin also lists them in the PRESET picker's "User" folder; the picker is read when the plugin loads, so a new
  preset appears there after the plugin is next loaded (the load browser shows it at once). DELETE removes the preset saved last; delete
  others in the MPC's browser.

## Controls worth knowing
- The LFO-2 trigger acts while it is held.
- The bender springs back to the middle when released. Letting go at the far left end cannot be told apart from reaching it, so a
  full-left bend cannot be held.

## Build
    ./build-sdk.sh test      # arm32, arm64 and native builds, parameter-order check, SDK host test
    ./build-sdk.sh beta      # a "Jupe-6 Beta" identity that installs beside the release
    python3 tools/make_tui.py [--preview]     # the skin; Blender runs in the analogspice-blender Docker image
    # docs/images/: copies of build/skin-preview/*.png; catalog.png is the PERFORM page at 2:1 for a catalog listing
    python3 tools/spice/vcf_check.py          # the filter against ngspice (needs build/vcf_dump from tests/vcf_dump.cpp)

`MPC_SDK` points at the MPC Plugin SDK (default `~/mpc-plugin-builder-sdk-next`). The skin's licensed fonts are not in the repository
(tools/fonts/FONTS.md); without them the committed `skins/` are used.

## Credits and licence
AGPL-3.0-only. The IR3109 device equations and the solving method follow [Lemus](https://github.com/lemus-dev/lemus)'s circuit models.
Resistor-array reconstructions: the "A to Synth" blog. Product names belong to their owners and are used only to say what is modelled.
