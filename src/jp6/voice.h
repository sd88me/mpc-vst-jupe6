// One JP-6 voice's signal path (docs/circuit.md): VCO-1 and VCO-2 (CEM3340, vco.h), the hybrid's wave
// select (4053s IC35A / IC38A: the selected waves summed at equal level), the BA662 pair as the MIXER
// (IC41A, IC42A: each wave sum through R51A 15k and RA8 into pin 3, I_ABC through R52A / R54A 68k, the
// output currents into R57A / R58A 2.2k), the VCF (vcf.h), the 1st VCA (CEM3360, IC50A, linear control) and
// the output coupling (C111A 10 uF into R73A / R74A 10k). The cross mod is VCO-2's triangle through a CEM3360
// (IC43AB, XMOD CV) and R41A 100k into VCO-1's linear FM input (pin 13, R40A 1M).
//
// Runs at the voice rate (the host rate times the oversampling); the control voltages arrive per host
// sample, already smoothed by the S/H model (engine.h).
#pragma once

#include "fastmath.h"
#include "vcf.h"
#include "vco.h"

#include <cmath>
#include <cstdint>

namespace jp6 {

// What the controller sets for a voice, per host sample.
struct VoiceCv {
	double hz1 = 261.6, hz2 = 261.6; // VCO frequencies (expo side, before linear FM)
	double width1 = 0.5, width2 = 0.5; // pulse high fraction
	double xmod = 0;      // cross-mod VCA (0..1)
	double mix = 0.5;     // MIXER (0 = VCO-1 .. 1 = VCO-2)
	double iAbc = 1e-6;   // VCF bias current
	double damp = 1.41;   // VCF damping
	double vca = 0;       // 1st VCA gain (0..1)
	bool low2 = false;    // VCO-2 at LOW: no audio-rate sync/aliasing concerns
};

struct VoiceWaves {
	bool tri1 = false, saw1 = true, pulse1 = false, square1 = false;
	bool tri2 = false, saw2 = true, pulse2 = false, noise2 = false;
	int sync = 0;   // 0 off, 1 VCO-1 resets VCO-2, 2 VCO-2 resets VCO-1
	int vcfMode = 0;
};

class Voice {
public:
	// The BA662's input drive: a single wave at full swing reaches tanh's argument kMixDrive (docs/circuit.md;
	// assumed: R51A 15k / RA8 1k are on the drawing, the wave hybrid's output level is not).
	static constexpr double kMixDrive = 0.6;
	static constexpr double kMixOut = 1.0 / 0.5370495669980353; // 1 / tanh(0.6): a single full wave = 1 unit (Vcf::kUnityIn volts)
	// The linear FM depth at full cross mod: VCO-1 swings over 0 .. (1 + kXmodDepth) of its frequency (pin 13
	// does not go through zero: the CEM3340's current stops at 0).
	static constexpr double kXmodDepth = 3.0;

	void prepare(double fs, uint32_t seed)
	{
		m_fs = fs;
		m_vcf.prepare(fs);
		m_noise = seed ? seed : 1;
		// output coupling: C111A 10 uF into 10k: 1.6 Hz
		m_dcA = std::exp(-2 * M_PI * 1.6 / fs);
		reset();
	}
	void reset()
	{
		m_vco1.reset(0);
		m_vco2.reset(0.37);
		m_vcf.reset();
		m_dcX = m_dcY = 0;
		m_sync1 = m_sync2 = -1;
	}

	// The VCF's control side, once per host sample (before the oversampled ticks).
	void setControl(const VoiceCv &cv) { m_vcf.setControl(cv.iAbc, cv.damp); }

	// One voice-rate sample.
	inline double tick(const VoiceCv &cv, const VoiceWaves &w)
	{
		// VCO-2 first (it can reset VCO-1, and it drives the cross mod)
		double wrap2 = -1, wrap1 = -1;
		const double dt2 = cv.hz2 / m_fs;
		const Waves o2 = m_vco2.tick(dt2, cv.width2, w.sync == 1 ? m_sync1 : -1.0, &wrap2);
		// linear FM: VCO-2's triangle through the XMOD VCA into pin 13
		double f1 = cv.hz1 * (1.0 + kXmodDepth * cv.xmod * double(m_tri2));
		if (f1 < 0)
			f1 = 0;
		const Waves o1 = m_vco1.tick(f1 / m_fs, cv.width1, w.sync == 2 ? wrap2 : -1.0, &wrap1);
		m_sync1 = wrap1; // VCO-1's reset this sample: VCO-2 takes it next sample (one sample late)
		m_tri2 = o2.tri;
		(void)m_sync2;

		double s1 = 0, s2 = 0;
		if (w.tri1) s1 += o1.tri;
		if (w.saw1) s1 += o1.saw;
		if (w.pulse1) s1 += o1.pulse;
		if (w.square1) s1 += o1.square;
		if (w.tri2) s2 += o2.tri;
		if (w.saw2) s2 += o2.saw;
		if (w.pulse2) s2 += o2.pulse;
		if (w.noise2) s2 += noise();
		// MIXER: the BA662 pair, I_ABC in proportion to the MIX CV and its complement
		const double mixed = kMixOut * ((1.0 - cv.mix) * fastTanh(kMixDrive * s1) + cv.mix * fastTanh(kMixDrive * s2));
		m_vcf.setMode(w.vcfMode);
		// into the VCF's input node, and back up from section 2's input divider
		const double y = m_vcf.tick(mixed * Vcf::kUnityIn) * (1.0 / Vcf::kIn2);
		// 1st VCA (CEM3360, linear control), output coupling
		const double v = y * cv.vca;
		const double hp = v - m_dcX + m_dcA * m_dcY;
		m_dcX = v;
		m_dcY = hp;
		return hp;
	}

	const VcfStats &vcfStats() const { return m_vcf.stats(); }

private:
	// VCO-2's NOISE: white, uniform, scaled to the waves' RMS (assumed: the noise source's level).
	inline double noise()
	{
		m_noise ^= m_noise << 13;
		m_noise ^= m_noise >> 17;
		m_noise ^= m_noise << 5;
		return (double(m_noise) * (2.0 / 4294967295.0) - 1.0) * 1.0;
	}

	double m_fs = 96000;
	Vco m_vco1, m_vco2;
	Vcf m_vcf;
	double m_sync1 = -1, m_sync2 = -1;
	float m_tri2 = 0;
	uint32_t m_noise = 1;
	double m_dcA = 0.9999, m_dcX = 0, m_dcY = 0;
};

} // namespace jp6
