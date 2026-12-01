// The JP-6 VCF as a circuit (docs/circuit.md 4): two series state-variable sections on the module board
// (Service Notes p.11 "VCF CIRCUIT (detail)", p.12 module board), each an M5218 summing amplifier (IC57A) and
// two IR3109 OTA integrators (IC56A, 330 pF: C102A / C104A, C105A / C103A) with the chip's P-MOS buffers, and a
// third IR3109 cell (IC57AB) as the resonance VCA in the damping path. An MC14551 (IC61) picks each section's
// output (LP = the second integrator, HP = the summer); the second section's input has the D10A / D11A
// 1S2473 pair against peak clipping. LPF = LP, LP; HPF = HP, HP; BPF = HP (section 1) then LP (section 2).
//
// Solved per sample: trapezoidal integration, Newton on the two capacitor voltages of each section (the
// sections only feed forward, so each is its own 2x2 solve), retried in shorter steps when it does not
// converge (the Lemus rule: never take an unconverged sample). The device equations (OTA tanh law and its
// gain drift with I_ABC, the buffer's soft top) follow Lemus's IR3109 decode (machines/sh101/core/vcf_ir3109,
// AGPL-3.0); the JP-6's resistor arrays (RA11-RA14: RM0891, RM0690, RM0688) have no published values, so
// their ratios are assumptions, listed in docs/circuit.md 4.4 with what would settle them.
#pragma once

#include <algorithm>
#include <cmath>
#include <cstdint>

#include "fastmath.h"

namespace jp6 {

struct VcfStats {
	uint64_t samples = 0, retried = 0, failed = 0; // samples solved, needing shorter steps, still unconverged
	uint64_t iterations = 0;                      // Newton iterations, retries included
};

class Vcf {
public:
	enum Mode { kLpf = 0, kBpf = 1, kHpf = 2 };

	// Device and network values (docs/circuit.md 4).
	static constexpr double kC = 330e-12;      // C102A..C105A (styrol, "P")
	static constexpr double kVt = 0.025693;    // kT/q at 25 C
	// RA11A divides the summer's / buffer's swing down to the OTA input. Assumed 1/62 (the ratio of the
	// SH-101's 68k / 68k / 560 network around the same chip): waits on RM0891's values.
	static constexpr double kAtten = 1.0 / 62.0;
	// RA14AB / R58A 33k into the resonance cell's input: assumed the same ratio.
	static constexpr double kAttenQ = 1.0 / 62.0;
	// The IR3109 buffer (P-MOS follower) tops out about 2.5 V above the bus (Lemus decode, OML measurement);
	// below it swings to the CAP pin's rail guard.
	static constexpr double kBufTop = 2.5, kBufKnee = 0.3;
	// The OTA outputs stop softly about a V_BE inside the chip's rails (+-7.3 V on the module board, p.12): the output
	// mirrors saturate (Lemus decode: tanh((CAP - rail +- V_BE) / 2 V_T) of the mirror's current). The knee is widened
	// to 4 V_T here, which keeps Newton's steps well conditioned; the limit sits within a few mV of the decode's.
	static constexpr double kCapHi = 7.3 - 0.65, kCapLo = -7.3 + 0.65, kRailVs = 4 * 0.025693;
	// M5218 on +-7.3 V (IR3109 / M5218 supply on the module board, p.12): output within about 1.2 V of the rails.
	static constexpr double kOpRail = 6.1;
	// The OTA's output current gain drifts with I_ABC: 1.022 at 1 uA, -0.143 % per e-fold (Lemus decode).
	static constexpr double kGain1uA = 1.02213, kGainPerE = 1.433e-3;
	// D10A / D11A: 1S2473 (1N4148 class), Is 2.52 nA, n 1.752 (Lemus's D30/D31 fit); through RA12A's divider,
	// which (assumed) puts the knee at about 3.2 V of section 1's output.
	static constexpr double kDiodeIs = 2.52e-9, kDiodeN = 1.752, kDiodeR = 10e3, kDiodeDiv = 0.25;

	void prepare(double fs)
	{
		m_fs = fs;
		m_t = 1.0 / fs;
		reset();
	}
	void reset()
	{
		for (auto &s : m_s)
			s = Section();
		m_stats = VcfStats();
		m_lastIabc = -1;
	}
	void setMode(int m) { m_mode = m; }

	// One sample. in: the mixer's output (volts). iAbc: the integrators' bias current (A, from the expo
	// converter). damp: the resonance cell's damping, as the section's 2 zeta at small signal (1.41 ~
	// Butterworth, 0 = the edge of oscillation; slightly negative self-oscillates). Returns the selected output.
	double tick(double in, double iAbc, double damp)
	{
		setControl(iAbc, damp);
		return tick(in);
	}

	// The control side, once per change (the voice calls it once per host sample; the oversampled ticks share it): the integrator
	// gain k = g_m / C in 1/s per volt of the summer's output (g_m = I_ABC atten / 2 V_T times the output-current gain), prewarped so
	// the poles sit where the circuit's do at any rate (bilinear warp); and the level compensation.
	void setControl(double iAbc, double damp)
	{
		if (iAbc == m_lastIabc && damp == m_damp)
			return;
		m_lastIabc = iAbc;
		m_damp = damp;
		const double gain = otaGain(iAbc);
		double w = iAbc * gain * kAtten / (2 * kVt * kC);
		const double wMax = 0.45 * 2 * M_PI * m_fs;
		if (w > wMax)
			w = wMax;
		m_wd = w * fastTanOverX(w * 0.5 * m_t);
		// Level compensation (Service Notes p.3b: "compensation means for level and prevention against peak clips"): each section's
		// input falls with its damping, to half at the edge of oscillation (assumed law, docs/circuit.md 4.5)
		m_comp = 0.5 * (1 + std::clamp(damp / 1.414, 0.0, 1.0));
	}

	// One sample with the last setControl().
	double tick(double in)
	{
		++m_stats.samples;
		const double y1 = solveSection(m_s[0], in * m_comp, m_wd, m_damp, m_mode == kLpf ? 0 : 1);
		// section 2's input: the diode pair against peak clipping (D10A, D11A) through RA12A
		const double y2in = diodeLimit(y1) * m_comp;
		return solveSection(m_s[1], y2in, m_wd, m_damp, m_mode == kHpf ? 1 : 0);
	}

	const VcfStats &stats() const { return m_stats; }
	// Probes for tests.
	double cap(int sec, int i) const { return m_s[sec].c[i]; }
	double poleHz(double iAbc) const { return iAbc * otaGain(iAbc) * kAtten / (2 * kVt * kC) / (2 * M_PI); }
	// The I_ABC that puts the poles at hz (the inverse of poleHz, two fixed-point steps on the gain drift).
	static double iAbcFor(double hz)
	{
		double i = 2 * M_PI * hz * 2 * kVt * kC / kAtten;
		for (int k = 0; k < 3; ++k)
			i = 2 * M_PI * hz * 2 * kVt * kC / (kAtten * otaGain(i));
		return i;
	}

	static double otaGain(double iAbc)
	{
		const double i = iAbc > 1e-12 ? iAbc : 1e-12;
		return kGain1uA - kGainPerE * fastLog(i / 1e-6);
	}

private:
	struct Section {
		double c[2] = {0, 0};   // the two CAP pins (BP, LP before their buffers), volts
		double f[2] = {0, 0};   // their slopes at the last sample (trapezoidal)
		double hp = 0;          // the summer's output at the last sample
		double p1[2] = {0, 0}, p2[2] = {0, 0}; // the CAP pins one and two samples back (the predictor)
	};

	// The buffer: OUT = CAP up to a soft top at kBufTop, as a hyperbolic smooth minimum (the P-MOS follower's
	// square-law knee: its gain falls slightly below 1 as CAP rises, as Lemus's decode has it), and its slope.
	static inline void buffer(double c, double &y, double &dy)
	{
		const double u = c - kBufTop, r = std::sqrt(u * u + kBufKnee * kBufKnee);
		y = 0.5 * (c + kBufTop - r);
		dy = 0.5 * (1 - u / r);
	}
	// The summer's output stage near the rails (soft, tanh-shaped over the last volt).
	static inline void opamp(double v, double &y, double &dy)
	{
		const double a = std::fabs(v);
		if (a < kOpRail - 1.0) {
			y = v;
			dy = 1;
			return;
		}
		const double knee = kOpRail - 1.0, t = fastTanh(a - knee);
		y = (v > 0 ? 1 : -1) * (knee + t);
		dy = 1 - t * t;
	}
	// tanh(x) and its slope for the OTA's input pair (x = atten v / 2 V_T)
	// tanh by Lambert's continued fraction to the 7th / 6th order: within 2e-8 for |x| < 2, 3e-6 at 3.5, 1e-4 near 4.97, where it
	// reaches 1 and is held there. One division instead of an exponential; its error against fastTanh is checked by renders.
	static inline double tanhCf(double x)
	{
		if (x > 4.97) return 1.0;
		if (x < -4.97) return -1.0;
		const double x2 = x * x;
		return x * (135135 + x2 * (17325 + x2 * (378 + x2))) / (135135 + x2 * (62370 + x2 * (3150 + x2 * 28)));
	}
	static inline void otaTanh(double v, double atten, double &t, double &dt)
	{
		const double x = atten * v / (2 * kVt);
		t = tanhCf(x);
		dt = (1 - t * t) * atten / (2 * kVt);
	}

	// The output mirrors near the rails: the fraction m of the OTA's current that reaches CAP at voltage c, for an
	// output t (its sign picks the rail it drives towards), and its derivatives in t and c. A logistic in the
	// distance to the rail, blended smoothly across t = 0.
	static inline void mirror(double t, double c, double &m, double &dmt, double &dmc)
	{
		if (std::fabs(c) < 5.6) { // more than 10 knee widths inside: the factor is 1 to 1e-5
			m = 1;
			dmt = dmc = 0;
			return;
		}
		const double zu = (kCapHi - c) / kRailVs, zd = (c - kCapLo) / kRailVs;
		const double su = zu > 30 ? 1.0 : 1.0 / (1.0 + fastExp(-zu)), sd = zd > 30 ? 1.0 : 1.0 / (1.0 + fastExp(-zd));
		const double dsu = -su * (1 - su) / kRailVs, dsd = sd * (1 - sd) / kRailVs;
		// blend: a = (1 + tanh(t / 0.05)) / 2 picks the upper rail's factor for t > 0
		const double th = fastTanh(t * 20.0), a = 0.5 * (1 + th), da = 10.0 * (1 - th * th);
		m = a * su + (1 - a) * sd;
		dmt = da * (su - sd);
		dmc = a * dsu + (1 - a) * dsd;
	}

	// The section's slopes for CAP voltages c: dc/dt = (w 2 V_T / atten) tanh(atten u / 2 V_T) with u the stage's
	// input voltage; the damping cell injects damp (2 V_T / atten_q) tanh(atten_q BP / 2 V_T) into the summer.
	// Returns the summer's output; fills f and the Jacobian J (d f_i / d c_j).
	static inline double slopes(const double *c, double in, double w, double damp, double *f, double J[2][2])
	{
		double bp, dbp, lp, dlp;
		buffer(c[0], bp, dbp);
		buffer(c[1], lp, dlp);
		double tq, dtq;
		otaTanh(bp, kAttenQ, tq, dtq);
		const double sq = 2 * kVt / kAttenQ;
		const double v = in - lp - damp * sq * tq;
		double hp, dhp;
		opamp(v, hp, dhp);
		const double si = 2 * kVt / kAtten;
		double t1, dt1, t2, dt2;
		otaTanh(hp, kAtten, t1, dt1);
		if (kAtten == kAttenQ) { // the damping cell and the second integrator see the same voltage: one tanh
			t2 = tq;
			dt2 = dtq;
		} else
			otaTanh(bp, kAtten, t2, dt2);
		double m0, dm0t, dm0c, m1, dm1t, dm1c;
		mirror(t1, c[0], m0, dm0t, dm0c);
		mirror(t2, c[1], m1, dm1t, dm1c);
		f[0] = w * si * t1 * m0;
		f[1] = w * si * t2 * m1;
		// d hp / d c0 = dhp * (-damp sq dtq dbp); d hp / d c1 = dhp * (-dlp)
		const double dh0 = dhp * (-damp * sq * dtq * dbp), dh1 = -dhp * dlp;
		const double g0 = w * si * (m0 + t1 * dm0t), g1 = w * si * (m1 + t2 * dm1t);
		J[0][0] = g0 * dt1 * dh0 + w * si * t1 * dm0c;
		J[0][1] = g0 * dt1 * dh1;
		J[1][0] = g1 * dt2 * dbp;
		J[1][1] = w * si * t2 * dm1c;
		return hp;
	}

	// One trapezoidal step of length h from the section's state; Newton from a predictor (quadratic through the
	// last three samples for full steps, linear from the slope for the retries' shorter ones). Returns converged.
	bool step(Section &s, double in, double w, double damp, double h, bool full)
	{
		const double c0[2] = {s.c[0], s.c[1]};
		double c[2];
		if (full) {
			c[0] = 3 * (s.c[0] - s.p1[0]) + s.p2[0];
			c[1] = 3 * (s.c[1] - s.p1[1]) + s.p2[1];
		} else {
			c[0] = s.c[0] + h * s.f[0];
			c[1] = s.c[1] + h * s.f[1];
		}
		double f[2], J[2][2];
		bool ok = false;
		double hp = s.hp;
		for (int it = 0; it < 8; ++it) {
			hp = slopes(c, in, w, damp, f, J);
			const double r0 = c[0] - c0[0] - 0.5 * h * (f[0] + s.f[0]);
			const double r1 = c[1] - c0[1] - 0.5 * h * (f[1] + s.f[1]);
			const double a = 1 - 0.5 * h * J[0][0], b = -0.5 * h * J[0][1];
			const double cc = -0.5 * h * J[1][0], d = 1 - 0.5 * h * J[1][1];
			const double det = a * d - b * cc;
			if (!(std::fabs(det) > 1e-300))
				break;
			const double d0 = (d * r0 - b * r1) / det, d1 = (a * r1 - cc * r0) / det;
			++m_stats.iterations;
			c[0] -= std::clamp(d0, -1.0, 1.0); // damped: never more than a volt a step
			c[1] -= std::clamp(d1, -1.0, 1.0);
			// Converged when the correction is under 100 uV: Newton converges quadratically, so what is left after it is of order
			// its square times the curvature (under 1e-7 V here). The slopes are carried to the corrected point along the Jacobian
			// (exact to that order too).
			if (std::fabs(d0) < 1e-4 && std::fabs(d1) < 1e-4) {
				f[0] -= J[0][0] * d0 + J[0][1] * d1;
				f[1] -= J[1][0] * d0 + J[1][1] * d1;
				ok = true;
				break;
			}
		}
		if (!(c[0] == c[0]) || !(c[1] == c[1])) { // NaN guard
			c[0] = c[1] = 0;
			ok = false;
		}
		if (!ok)
			hp = slopes(c, in, w, damp, f, J);
		s.c[0] = c[0];
		s.c[1] = c[1];
		s.f[0] = f[0];
		s.f[1] = f[1];
		s.hp = hp;
		return ok;
	}

	double solveSection(Section &s, double in, double w, double damp, int outHp)
	{
		const Section start = s;
		if (!step(s, in, w, damp, m_t, true)) {
			++m_stats.retried;
			bool ok = false;
			for (int parts = 2; parts <= 16 && !ok; parts *= 2) {
				s = start;
				ok = true;
				for (int k = 0; k < parts; ++k)
					ok = step(s, in, w, damp, m_t / parts, false) && ok;
			}
			if (!ok)
				++m_stats.failed;
		}
		s.p2[0] = start.p1[0];
		s.p2[1] = start.p1[1];
		s.p1[0] = start.c[0];
		s.p1[1] = start.c[1];
		if (outHp)
			return s.hp;
		double lp, dlp;
		buffer(s.c[1], lp, dlp);
		return lp;
	}

	// The antiparallel pair to ground behind RA12A: v solves (x - v) / R = 2 Is sinh(v / n V_T) for x = u kDiodeDiv;
	// seen back through the divider it limits section 2's input softly from about 3.2 V of section 1's output.
	// Solved once into a table over x (monotonic), read with linear interpolation.
	struct DiodeTable {
		static constexpr int kN = 4096;
		static constexpr double kX = 4.0; // |x| covered; beyond it the pair is far into conduction (extrapolated)
		float v[kN + 1];
		DiodeTable()
		{
			const double nvt = kDiodeN * kVt;
			double vv = 0;
			for (int i = 0; i <= kN; ++i) {
				const double x = -kX + 2 * kX * i / kN;
				vv = std::fabs(x) < 0.3 ? x : (x > 0 ? 0.3 : -0.3);
				for (int it = 0; it < 60; ++it) {
					const double F = (vv - x) / kDiodeR + 2 * kDiodeIs * std::sinh(vv / nvt);
					const double dF = 1 / kDiodeR + 2 * kDiodeIs * std::cosh(vv / nvt) / nvt;
					const double d = F / dF;
					vv -= std::clamp(d, -0.05, 0.05);
					if (std::fabs(d) < 1e-12)
						break;
				}
				v[i] = float(vv);
			}
		}
	};
	static const DiodeTable &diodeTable()
	{
		static const DiodeTable &t = *new DiodeTable(); // never destroyed (no static destructors at dlclose)
		return t;
	}
	double diodeLimit(double u)
	{
		const double x = u * kDiodeDiv;
		const DiodeTable &t = *m_diode;
		double pos = (x + DiodeTable::kX) * (DiodeTable::kN / (2 * DiodeTable::kX));
		if (pos < 0)
			pos = 0;
		if (pos > DiodeTable::kN - 1e-9)
			pos = DiodeTable::kN - 1e-9;
		const int i = int(pos);
		const double fr = pos - i;
		return (t.v[i] + (t.v[i + 1] - t.v[i]) * fr) / kDiodeDiv;
	}
	const DiodeTable *m_diode = &diodeTable();

	double m_fs = 96000, m_t = 1 / 96000.0;
	int m_mode = kLpf;
	double m_lastIabc = -1, m_damp = 1.414, m_wd = 0, m_comp = 1;
	Section m_s[2];
	VcfStats m_stats;
};

} // namespace jp6
