# Jupe-6 notes (2026-12-01)

Offline only: nothing here has been installed on a device or listened to by the user.

## Sources (private/, not in the repo)
JP-6 Service Notes (module board circuit diagram p.12, VCF detail p.11, circuit description p.3b-4b, specifications p.1a), Owner's Manual
(controls, specifications p.38-39), eight panel photos. Every value in `src/jp6/*.h` that is not from those is marked "assumed".

## What is modelled as a circuit
- VCO: CEM3340 behaviour (saw core, derived triangle and pulse, external hard sync both ways, linear FM pin), polyBLEP/BLAMP.
- Cross mod: VCO-2 triangle through the CEM3360 (IC43AB) into VCO-1's linear FM pin (read from the p.12 drawing).
- MIXER: the BA662 pair (tanh drive, assumed level).
- VCF: two IR3109 state-variable sections (M5218 summers, 330 pF), resonance cell, D10A/D11A limiter, per-sample trapezoidal + Newton.
  Device equations (tanh law, gain drift with I_ABC, buffer knee, mirror saturation) follow Lemus's IR3109 decode (AGPL).

## Checked
- `./build-sdk.sh test` (SDK 1.1, host_sim): 19 PASS. `tests/render.cpp`: finite, no unconverged VCF samples in 8 workloads.
- `tools/spice/vcf_check.py` (ngspice, 50 ms, last 40% compared): error under the signal at 96 kHz: -70 dB (Butterworth) .. -41 dB (hard-driven),
  -12 dB for a hard-driven Q~56 case (-5 / -12 / -38 dB at 48 / 96 / 192 kHz: it converges with rate, so it is discretisation), and
  -24 dB for a 300 Hz resonant, 2 V case that does not change with rate. Explained 2026-12-02 (`tools/spice/vcf_harmonics.py`): harmonics 1-15
  of the steady state agree with ngspice to about -50 dB (fundamental within 0.1 %); the time-domain error falls as the window moves later
  (-25 / -29 / -31.5 dB from 30 / 64 / 85 ms), so what is left is the slowly decaying start-up ring at the filter's own 300 Hz, whose phase
  drifts slightly over many high-Q cycles. Not a model difference.
  Small-signal gain and phase at Q~56 (damp 0.05): within 0.7 % of ngspice at 96 kHz, 0.2 % at 192 kHz.
- Beta ("Jupe-6 Beta", uid Jv6B): the first skin's build installed on the Live III and MPC restarted 2026-12-01 (the user played it). The
  redesigned skin and button rules (2026-12-02) are built and host-tested but **not yet on the device** (the Live III was offline).

## CPU (Live III, `tests/bench_device.cpp` pinned with taskset, 48 kHz, 128-sample blocks, MPC running alongside; 2026-12-01)
| | A76 (core 5) mean / worst block | A55 (core 1) mean |
|---|---|---|
| first build, HQ, 6 voices | 65-70 % / 116-151 % | 113-137 % |
| after the CPU round, HQ, 6 voices | 32-39 % / 56-69 % | not rerun |
| after the CPU round, ECO, 6 voices | 19-26 % / 45-55 % | not rerun |
| after the CPU round, HQ, 1 voice | 5.5 % / 33 % | |
The worst blocks include the note-on block and whatever else the MPC was doing (1 voice still shows 33 %). The CPU round left the sound within
3 LSB (16-bit) of the golden renders. `-O3 -ffast-math` would add only ~5 %, so the SDK's own flags stay. Gen1 (Force, armv7) not measured.

## Assumed (waits on data)
See docs/circuit.md. Since 2026-12-03 the VCF's resistor arrays, level compensation, peak-clip network and the resonance law's shape come
from the circuit (the 1/62 attenuators, the old resonance and compensation laws and the interstage diode limiter were wrong and are gone).
No comparison against a real unit exists. The ngspice figures under "Checked" above are the earlier model's; the new model's are in
docs/circuit.md.

## Not done
Stereo/chorus (the JP-6 has none), split/whole key modes and the dual-patch layer, tape and patch memory, Gen1 CPU measurement, device test.
Skin (fixed 2026-12-01: lit buttons now red, colliding slider scale numbers moved or dropped). The SDK validator's Q-Link warnings remain (0 errors):
they come from the full-page naming keyboard's keys overlapping each page's rectangles, by design.
Assumed values that only affect the overload character (the 1/62 attenuators) do not change cutoff: the cutoff law comes from the specified 5 Hz - 30 kHz
range. Values with no source in the manuals (resonance law, level compensation, tuning spread, S/H settling) were left as they are: inventing numbers
would not make them less assumed.


## 2026-12-03: MPC preset files, tile, device findings (Live III, MPC OS 3.11.0.12, offline + device)

- The PRESET picker lists `<plugin folder>/Presets/*.xpl` (folders from the file names) and is read when the plugin loads; it never lists
  the VST program list once `Presets/` exists. The MPC's own save icon (and SAVE here) write to `<drive>/MPC Documents/Plugin Presets/
  Instruments/<plugin folder>/`, which only the load browser reads; the plugin mirrors those into `Presets/` as `100-User-<name>.xpl`.
- A preset loads only if its `file=` is the library's exact path; the plugin rewrites the SDK's `@LIBRARY@` placeholder at load.
- `ResetOnGestureEnd` returns a control to its minimum, not the parameter's default: a Button resets in the same millisecond as the tap
  (no hold); a drag-type strip never registers a plain touch; `AbsoluteRotaryKnob` strip registers the touch and holds the value until
  the finger lifts (the LFO-2 trigger, any touch gives 0.24). The bender (a drag strip) resets to its minimum on release: the plugin
  treats a jump to the minimum from beyond 5 % of the travel as a release and moves the lever to the middle.
- Sounds mode tile (270 x 110) and Track Edit icon (64 x 64): `tools/make_tile.sh` (the SDK's `make_tile.py`).
- Built against the MPC Plugin SDK 1.2-dev (the build with preset files).

## 2026-12-03: 1.0.0, the VCF from the resistor arrays (offline)
Factory bank re-measured old against new filter (C major chord, host harness): most sounds 0-3 dB quieter (the real level compensation),
Random Bloop -9 dB, Sweep Siren +7 dB (self-oscillation is louder: its VCA level lowered to 7). x86 engine CPU unchanged.

## 2026-12-03: Force (Gen1, armv7, MPC OS 3.10.1.12), 1.0.0 (device, MPC running)
Engine bench (`tests/bench_device.cpp`, cortex-a17 -O2, 48 kHz / 128, pinned; mean / worst block, % of real time), core 3 | core 1:
| | HQ | ECO |
|---|---|---|
| 1 voice saw | 15/17 \| 16/22 | 11/24 \| 10/17 |
| 6 voices pad | 96/309 \| 89/97 | 62/80 \| 56/72 |
| 6 voices res + sweep | 124/205 \| 109/161 | 75/114 \| 67/105 |
| 6 voices sync + xmod | 101/137 \| 91/103 | 63/83 \| 57/95 |
The 32-bit plugin passed the SDK host test on the device (19/19, from a temp folder; 29-32 % average over a run whose chord is not held
throughout, at 44.1 kHz). Installed on the SD card; after the restart the user reported it loads OK in MPC (tested.json, also for the Live III).

## 2026-12-29: 1.0.2, 1.0.1 refused by MPC ("Please update MPC 3 Software") (reports from users)
- 1.0.1's `version.xml` said `<uiversion>0.1.0.1</uiversion>`; 1.0.0 said `0.1.0.0`, the highest the SDK's `validate.py` accepts. #1 and #3
  report the message with 1.0.1 (#3 and a comment on #1: Live III, MPC OS 3.11). Where the higher number came from is not known: check
  `version.xml` in the built folder before a release.
- 1.0.2 is the published 1.0.1 SDK zip with `version.xml` (version 1.0.2.0, uiversion 0.1.0.0) and `plugin.json` (version) changed, nothing
  else. It passes the catalog conversion and check for both builds. Device (2026-12-29, Live III,
  MPC OS 3.11.0.12): installed over 1.0.0, MPC restarted, the log shows the arm64 plugin loading and the user reported it works. 1.0.1 was not
  installed here first, so the refusal was not reproduced. Force (Gen1): 1.0.2 not tested.
- The 1.0.1 entries in `tested.json` (carried over from the 1.0.0 test, never run) are removed.
