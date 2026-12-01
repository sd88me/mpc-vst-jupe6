# Jovian-6 notes (2026-12-01)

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
- `tools/spice/vcf_check.py` (ngspice): error under the signal at 96 kHz: -70 dB (Butterworth) .. -41 dB (hard-driven), **-19 dB near self-oscillation
  and -29 dB for a 300 Hz resonant, hard-driven case**. The near-oscillation cases are sensitive and are not yet explained: open item.

## Assumed (waits on data)
RA11-RA14 resistor-array values (the 1/62 attenuators), the resonance law, level compensation, the S/H settling, the envelope and LFO
curves (no firmware dump: built from the manuals' time ranges), VCO tuning spread, noise level. No comparison against a real unit exists.

## Not done
Stereo/chorus (the JP-6 has none), split/whole key modes and the dual-patch layer, tape and patch memory, Gen1 CPU measurement, device test.
Skin: the translucent buttons light peach rather than red; some scale numbers touch neighbouring sliders; SDK validator gives Q-Link-rectangle
warnings (0 errors).
