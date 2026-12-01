// One CEM3340 VCO as the JP-6 uses it (Service Notes p.3b, p.12; docs/circuit.md 2): the saw core's
// ramp and reset, the triangle and pulse it derives (pulse = the saw against the PW voltage), the
// EHM-S226W83S hybrid that brings the waves to equal levels, hard sync wired externally (the chip's own
// SYNC disabled), and the linear FM input (pin 13 through R40A 1M), which the cross mod drives.
//
// Waves are naive shapes from the phase with 2-point polyBLEP / polyBLAMP corrections at every
// discontinuity (wrap, pulse edges, triangle corners, sync resets), placed at their exact times within
// the sample; outputs are one sample late (the correction before an event needs the event).
#pragma once

#include <cmath>

namespace jp6 {

struct Waves {
	float tri = 0, saw = 0, pulse = 0, square = 0;
};

class Vco {
public:
	void reset(double phase = 0)
	{
		m_p = phase;
		for (int i = 0; i < 4; ++i)
			m_hold[i] = m_next[i] = 0;
		m_lastW = 0.5;
		Waves w = naive(m_p, m_lastW);
		m_hold[0] = w.tri;
		m_hold[1] = w.saw;
		m_hold[2] = w.pulse;
		m_hold[3] = w.square;
	}

	// Advance one sample. dt: cycles per sample (> 0); width: the pulse's high fraction (0 .. 0.5);
	// syncAt: the master's reset within this sample as a fraction 0 .. 1 from its start, or < 0 for none.
	// Returns the waves for the previous sample; *wrapAt gets this sample's own reset (natural or synced)
	// as a fraction, or -1.
	Waves tick(double dt, double width, double syncAt, double *wrapAt)
	{
		if (dt > 0.45)
			dt = 0.45;
		if (dt < 0)
			dt = 0;
		m_w = width;
		m_dt = dt;
		double t = 0; // time consumed in this sample (0 .. 1)
		double ownWrap = -1;
		if (syncAt >= 0 && syncAt <= 1) {
			run(t, syncAt, ownWrap);
			// the reset: every wave jumps from its value at the reset phase to phase 0
			resetAt(syncAt);
			ownWrap = syncAt;
		}
		run(t, 1.0, ownWrap);
		*wrapAt = ownWrap;
		// emit: the held sample plus its "before" corrections; hold this one with its "after" ones
		Waves out;
		out.tri = float(m_hold[0]);
		out.saw = float(m_hold[1]);
		out.pulse = float(m_hold[2]);
		out.square = float(m_hold[3]);
		const Waves now = naive(m_p, m_w);
		m_hold[0] = now.tri + m_next[0];
		m_hold[1] = now.saw + m_next[1];
		m_hold[2] = now.pulse + m_next[2];
		m_hold[3] = now.square + m_next[3];
		for (double &n : m_next)
			n = 0;
		m_lastW = m_w;
		return out;
	}

	double phase() const { return m_p; }

private:
	// tri: -1 at phase 0 up to +1 at 0.5, back down; saw: -1 .. +1 rising; pulse / square: +1 while phase < width.
	static Waves naive(double p, double w)
	{
		Waves v;
		v.tri = float(p < 0.5 ? 4 * p - 1 : 3 - 4 * p);
		v.saw = float(2 * p - 1);
		v.pulse = (w > 0 && p < w) ? 1.f : -1.f;
		v.square = p < 0.5 ? 1.f : -1.f;
		return v;
	}

	// A step of height h at time te (fraction of this sample from its start): the held (previous) sample
	// gets +h (1 - d)^2 / 2 with d = te (its distance to the event), this sample -h (1 - d)^2 / 2 with d = 1 - te.
	void blep(int wave, double te, double h)
	{
		const double a = te, b = 1 - te;
		m_hold[wave] += h * (1 - a) * (1 - a) * 0.5;
		m_next[wave] -= h * (1 - b) * (1 - b) * 0.5;
	}
	// A slope change of ds (per sample) at te: both neighbours get ds (1 - d)^3 / 6.
	void blamp(int wave, double te, double ds)
	{
		const double a = te, b = 1 - te;
		m_hold[wave] += ds * (1 - a) * (1 - a) * (1 - a) / 6;
		m_next[wave] += ds * (1 - b) * (1 - b) * (1 - b) / 6;
	}

	// Advance the phase from time t to tEnd, applying the natural events on the way.
	void run(double &t, double tEnd, double &ownWrap)
	{
		int guard = 0;
		while (t < tEnd && guard++ < 8) {
			const double span = tEnd - t;
			const double pEnd = m_p + m_dt * span;
			// the next threshold ahead of m_p: the pulse edge, 0.5, 1
			double thr = 1.0;
			int kind = 2;
			if (m_w > 0 && m_p < m_w && m_w < thr) {
				thr = m_w;
				kind = 0;
			}
			if (m_p < 0.5 && 0.5 < thr) {
				thr = 0.5;
				kind = 1;
			} else if (m_p < 0.5 && 0.5 == thr && kind == 0) {
				kind = 3; // pulse edge at exactly 0.5 (square width): both
			}
			if (pEnd < thr || m_dt <= 0) {
				m_p = pEnd;
				t = tEnd;
				break;
			}
			const double te = t + (thr - m_p) / m_dt;
			const double slope = 4 * m_dt; // the triangle's change per sample
			if (kind == 0 || kind == 3)
				blep(2, te, -2); // pulse falls
			if (kind == 1 || kind == 3) {
				blep(3, te, -2);           // square falls
				blamp(0, te, -2 * slope);  // triangle peak
			}
			if (kind == 2) {
				blep(1, te, -2);          // saw resets
				if (m_w > 0)
					blep(2, te, 2);       // pulse rises
				blep(3, te, 2);           // square rises
				blamp(0, te, 2 * slope);  // triangle trough
				ownWrap = te;
				m_p = 0;
			} else
				m_p = thr + 1e-12;
			t = te;
		}
	}

	// The sync reset at te: each wave steps from its value at the current phase to its value at 0, and the
	// triangle's slope changes from its current direction to rising.
	void resetAt(double te)
	{
		const Waves a = naive(m_p, m_w), b = naive(0, m_w);
		blep(0, te, double(b.tri) - a.tri);
		blep(1, te, double(b.saw) - a.saw);
		blep(2, te, double(b.pulse) - a.pulse);
		blep(3, te, double(b.square) - a.square);
		if (m_p >= 0.5)
			blamp(0, te, 8 * m_dt); // falling (-4 dt) to rising (+4 dt)
		m_p = 0;
	}

	double m_p = 0, m_dt = 0, m_w = 0.5, m_lastW = 0.5;
	double m_hold[4] = {}, m_next[4] = {};
};

} // namespace jp6
