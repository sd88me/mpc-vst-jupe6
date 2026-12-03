// The panel's settings as the engine reads them (docs/circuit.md): sliders and knobs 0..1 (the panel's 0-10),
// switches as small integers. Plain data, copied whole into the engine at each block.
#pragma once

namespace jp6 {

enum LfoWave { kLfoTri = 0, kLfoSaw, kLfoSquare, kLfoRandom };
enum Sync { kSyncOff = 0, kSync1to2, kSync2to1 }; // "VCO-1 -> VCO-2": VCO-2 is reset by VCO-1
enum Assign { kSolo = 0, kUnison, kSoloUnison, kPoly1, kPoly2 };
enum ArpMode { kArpOff = 0, kArpUp, kArpDown, kArpUpDown, kArpDownUp };
enum Glide { kGlideOff = 0, kPortamento, kGlissando };

struct Patch {
	// LFO-1
	float lfoRate = 0.5f, lfoDelay = 0;
	int lfoWave = kLfoTri;
	// VCO MOD
	float vcoModLfo = 0, vcoModEnv = 0;
	bool vcoModTo1 = true, vcoModTo2 = true;
	// PWM
	float pw = 0, pwm = 0;
	int pwmSrc = 1; // 0 ENV-1, 1 LFO
	// VCO-1
	float xmodManual = 0, xmodEnv = 0;
	int vco1Range = 0; // semitones from 8' (-24 = 32' .. +24 = 2')
	bool v1Tri = false, v1Saw = true, v1Pulse = false, v1Square = false;
	int sync = kSyncOff;
	// VCO-2: range 0 = LOW, 1..49 = 32' .. 2' chromatic (25 = 8'), 50 = HIGH
	int vco2Range = 25;
	float vco2Tune = 0; // cents, -50 .. +50
	bool v2Tri = false, v2Saw = true, v2Pulse = false, v2Noise = false;
	// MIXER
	float mix = 0.5f;
	// VCF
	int vcfMode = 0; // 0 LPF, 1 BPF, 2 HPF
	float vcfFreq = 1.0f, vcfRes = 0;
	int vcfEnvSrc = 1; // 0 ENV-1, 1 ENV-2
	float vcfEnv = 0, vcfLfo = 0, vcfKybd = 0.5f;
	// VCA
	float vcaLevel = 1.0f, vcaLfo = 0;
	// ENV-1, ENV-2
	bool env1Invert = false;
	float e1a = 0, e1d = 0.5f, e1s = 0.5f, e1r = 0.3f, e1kf = 0;
	float e2a = 0, e2d = 0.5f, e2s = 1.0f, e2r = 0.3f, e2kf = 0;
	// Performance
	float glideTime = 0;
	int glide = kGlideOff;
	int arpMode = kArpOff, arpRange = 1;
	float arpRate = 0.5f;
	int arpSync = 0; // 0 = free (RATE), else a division of the host tempo
	int assign = kPoly1;
	float detune = 0.3f;
	bool hold = false;
	float bendVco = 0.2f, bendVcf = 0;
	bool bendTo1 = true, bendTo2 = true, bendWide = false;
	float lfo2Vco = 0.3f, lfo2Vcf = 0, lfo2Rate = 0.5f, lfo2Rise = 0.3f;
	bool lfo2Trig = false;  // the LFO-2 button
	float bendLever = 0;    // the on-screen bender, -1 .. 1 (added to MIDI pitch bend)
	float volume = 0.7f;
	float masterTune = 0; // cents
};

} // namespace jp6
