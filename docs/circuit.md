# Jupe-6: the circuit, and where each value comes from

Sources: JP-6 Service Notes (June 1983: circuit description p.3b-4b, module board and "VCF CIRCUIT (detail)" p.11-13, parts list p.23-25),
Owner's Manual (p.38-39). Values marked **assumed** have no source in them.

## Signal path (one voice)
VCO-1 / VCO-2 (CEM3340) -> wave selects (4053 IC35A / IC38A) -> MIXER (BA662 IC41A / IC42A) -> VCF -> 1st VCA (CEM3360 IC50A) ->
output coupling (C111A 10 uF into 10k). Cross mod: VCO-2's triangle through a CEM3360 (IC43AB) into VCO-1's linear FM pin (R41A 100k,
R40A 1M).

## VCOs
CEM3340 behaviour: saw core, derived triangle and pulse, external hard sync both ways, linear FM that stops at zero current. The
EHM-S226W83S hybrid equalises the wave levels. Band limiting: polyBLEP / polyBLAMP. Cross-mod depth: **assumed**.

## Mixer
BA662 pair; input divider R51A 15k / RA8 1k, I_ABC through R52A / R54A 68k, outputs summed into R57A 2.2k. The wave hybrid's output
level is not published: a single wave drives tanh to 0.6 (**assumed**).

## VCF
Two series state-variable sections: M5218 summer, two IR3109 OTA integrators on 330 pF, a third IR3109 cell as the resonance VCA.

### Resistor arrays
The Service Notes list RA11A-D / RA14 = RM0891, RA12A-D = RM0690, RA13A-D = RM0688 (p.11) but print no values. The values here are the
reconstructions published at <http://atosynth.blogspot.com/2016/03/roland-resistor-nets-for-ir3109.html> (from the MKS-80 notes and
reasoning; not measured). Each reconstructed net matches the pinout on the JP-6 drawing pin for pin.

| array | net | use on the JP-6 |
|---|---|---|
| RM0891 | 4 x (68k in, 560 to common) | integrator inputs (RA11), resonance cell inputs (RA14) |
| RM0690 | 2 x (47k in, 10k and 33k to common) | section 1 input; section 2's diode network (RA12) |
| RM0688 | 2 x (3 or 4 x 100k to a node) | the summers (RA13) |

### What follows from them
- Integrator OTA input = 560 / 68560 of the summer / buffer output.
- Section 1: the summer's output = 0.281 x mixer node - LP - damping. The mixer node also feeds the resonance cell through R58A 33k,
  so the passband gain is 0.281 + 2.06 d (d: the section's damping): the **level compensation**, falling as the resonance rises.
- Section 2: fed through R65A / R66A 56k (gain 100/156). Its band-pass output reaches the + input through 47k / 10k, D10A / D11A
  (1S2473) and 33k: extra damping on large swings (the "prevention against peak clips", p.3b).

### Resonance and cutoff
- Cutoff: 5 Hz - 30 kHz (specification) through the IR3109's expo converter.
- Resonance: the CV reaches the expo input through R68 130k over the 1.2k posistor: 9.1 mV per volt, 18 mV per octave, so the damping
  current falls 5.1 octaves over a 10 V CV (the CV span is **assumed** 10 V; p.4b gives about 10.7 V for the S/H outputs).
- Its two ends are set by trimmer VR9: d = 2 at 0 and self-oscillation from 9.5 are **assumed**.

### Other device values
IR3109 tanh law, gain drift with I_ABC, buffer knee and output-mirror saturation follow Lemus's IR3109 decode (AGPL-3.0). M5218 rails
from the +-7.3 V supply. Diode: 1N4148-class fit.

### Solver
Trapezoidal, Newton per section, shorter steps on non-convergence. `tools/spice/vcf_check.py` against ngspice (same circuit, the diode
network as parts), 2026-12-03, offline: error under the signal at 96 kHz -44 to -69 dB over seven cases.

## Controller (assumed except where noted)
The slave CPU scans the S/H channels every 2.6 ms (p.4b). Not known without a firmware dump or a unit: S/H settling (0.8 ms), envelope
and LFO curves (their time and rate ranges are from the manuals), VCO tuning spread after Computune, noise level, output scaling.

## What would settle the rest
Measurements of RM0690 / RM0891 / RM0688; the voltage at IR3109 pin 9 (resonance) at slider 0 and 10 on an adjusted unit; the hybrid's
wave amplitude at the 4053; recordings of envelopes, LFO and self-oscillation from a real JP-6.
