// Jupe-6's engine: six voices (vco.h, vcf.h, voice.h) and what the JP-6's CPUs do around them (docs/circuit.md):
// key assign (SOLO, UNISON, SOLO UNISON, POLY-1, POLY-2, HOLD), the arpeggio, glide, ENV-1 / ENV-2, LFO-1, the
// bender and LFO-2, and the control voltages they make, refreshed per voice every 2.6 ms as the slave CPU's S/H
// scan does (Service Notes p.4b) and smoothed by the S/H outputs. The JP-6's firmware is not dumped here, so its
// envelope and LFO curves are built from the owner's manual and service-notes specifications (docs/circuit.md).
//
// render() takes the host's MIDI per block and writes mono audio; voices run at the host rate times the
// oversampling (2 = HQ, 1 = ECO) and are decimated once, after they are summed.
#pragma once

#include "fastmath.h"
#include "patch.h"
#include "voice.h"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>

namespace jp6 {

struct Event {
	int frame = 0;
	uint8_t b[3] = {0, 0, 0};
};

// A 2x half-band decimator (windowed sinc, Kaiser beta 8, 63 taps; polyphase, zero taps skipped).
class HalfBand {
public:
	static constexpr int kHalf = 32;
	HalfBand()
	{
		double h[63];
		const int M = 62;
		auto i0 = [](double x) {
			double s = 1, t = 1;
			for (int k = 1; k < 30; ++k) {
				t *= (x / (2 * k)) * (x / (2 * k));
				s += t;
			}
			return s;
		};
		double sum = 0;
		for (int n = 0; n < 63; ++n) {
			const double m = n - M / 2.0;
			const double sinc = m == 0 ? 0.5 : std::sin(M_PI * 0.5 * m) / (M_PI * m);
			const double r = 2.0 * n / M - 1.0;
			h[n] = sinc * i0(8.0 * std::sqrt(std::max(0.0, 1 - r * r))) / i0(8.0);
			sum += h[n];
		}
		for (int j = 0; j < kHalf; ++j)
			m_he[j] = float(h[2 * j] / sum);
		m_hc = float(h[31] / sum);
	}
	void reset()
	{
		std::memset(m_b, 0, sizeof m_b);
		std::memset(m_a, 0, sizeof m_a);
		m_p = 0;
	}
	// two input samples (a = the earlier) -> one output
	inline float decimate(float a, float b)
	{
		m_p = m_p == 0 ? kHalf - 1 : m_p - 1;
		m_b[m_p] = m_b[m_p + kHalf] = b;
		m_a[m_p] = m_a[m_p + kHalf] = a;
		float s = m_hc * m_a[m_p + 15];
		const float *x = m_b + m_p;
		for (int j = 0; j < kHalf; ++j)
			s += m_he[j] * x[j];
		return s;
	}

private:
	float m_he[kHalf] = {}, m_hc = 0.5f;
	float m_b[2 * kHalf] = {}, m_a[2 * kHalf] = {};
	int m_p = 0;
};

// ENV-1 / ENV-2 as the firmware runs them (docs/circuit.md): times from the sliders, exponential segments (attack
// towards an overshoot target, decay and release to -60 dB in the slider's time), KEY FOLLOW shortening them
// for higher keys. Ticked once per S/H scan.
struct Env {
	enum Stage { kIdle, kAttack, kDecay, kSustain, kRelease };
	int stage = kIdle;
	double level = 0;

	void gateOn() { stage = kAttack; }
	void gateOff()
	{
		if (stage != kIdle)
			stage = kRelease;
	}
	// a, d, s, r: the sliders (0..1); scale: the key follow factor on times; dt: the scan period (s)
	void tick(double a, double d, double s, double r, double scale, double dt)
	{
		switch (stage) {
		case kAttack: {
			const double t = attackTime(a) * scale;
			// 1.25 (1 - e^(-T / tau)) = 1 at T: tau = T / ln 5
			const double k = 1 - std::exp(-dt * 1.6094379 / t);
			level += (1.25 - level) * k;
			if (level >= 1.0) {
				level = 1.0;
				stage = kDecay;
			}
			break;
		}
		case kDecay: {
			const double t = decayTime(d) * scale;
			level = s + (level - s) * std::exp(-dt * 6.9077553 / t);
			if (std::fabs(level - s) < 1e-4)
				stage = kSustain;
			break;
		}
		case kSustain:
			level = s;
			break;
		case kRelease: {
			const double t = decayTime(r) * scale;
			level *= std::exp(-dt * 6.9077553 / t);
			if (level < 1e-5) {
				level = 0;
				stage = kIdle;
			}
			break;
		}
		default:
			level = 0;
		}
	}
	// Owner's manual p.38: attack to 18 s, decay and release to 20 s. The low ends (1 ms, 2 ms) are the scan's.
	static double attackTime(double x) { return 0.0015 * std::exp(x * std::log(18.0 / 0.0015)); }
	static double decayTime(double x) { return 0.003 * std::exp(x * std::log(20.0 / 0.003)); }
};

class Engine {
public:
	static constexpr int kVoices = 6;
	static constexpr double kScan = 0.0026; // the slave CPU's S/H cycle (Service Notes p.4b)
	// The S/H outputs' settling (assumed: hold capacitor through the 4051's on-resistance and the buffer): 0.8 ms.
	static constexpr double kShTau = 0.0008;

	bool eco = false;
	Patch patch;

	void prepare(double fs, int maxBlock)
	{
		m_fs = fs;
		m_os = eco ? 1 : 2;
		m_fsv = fs * m_os;
		for (int v = 0; v < kVoices; ++v) {
			m_voices[v].prepare(m_fsv, 0x9E3779B9u * uint32_t(v + 1));
			m_vs[v] = VoiceState();
			m_vs[v].offset1 = kVcoErr[v][0];
			m_vs[v].offset2 = kVcoErr[v][1];
		}
		m_scanLen = std::max(1, int(std::lround(kScan * fs)));
		m_scanPos = 0;
		m_shK = 1 - std::exp(-1.0 / (kShTau * fs));
		m_hb.reset();
		(void)maxBlock;
		m_nKeys = 0;
		m_arpN = 0;
		allNotesOff();
	}

	void allNotesOff()
	{
		m_nKeys = 0;
		m_nPhys = 0;
		m_sustain = false;
		for (auto &s : m_vs) {
			s.gate = false;
			s.env1.gateOff();
			s.env2.gateOff();
		}
		m_arpPlaying = -1;
	}

	// Host tempo, for the arpeggio's sync divisions.
	void setTransport(double bpm, bool playing, double ppq)
	{
		m_bpm = bpm;
		m_playing = playing;
		m_ppq = ppq;
	}

	// Render n host samples of mono into out.
	void render(float *out, int n, const Event *ev, int nev)
	{
		int e = 0;
		for (int i = 0; i < n; ++i) {
			while (e < nev && ev[e].frame <= i)
				midi(ev[e++]);
			if (m_scanPos == 0)
				scan();
			if (++m_scanPos >= m_scanLen)
				m_scanPos = 0;
			arpTick();
			out[i] = sample();
		}
		while (e < nev)
			midi(ev[e++]);
	}

	// Probes for tests.
	int activeVoices() const
	{
		int k = 0;
		for (const auto &s : m_vs)
			k += s.awake ? 1 : 0;
		return k;
	}
	VcfStats vcfStats() const
	{
		VcfStats t;
		for (const auto &v : m_voices) {
			t.samples += v.vcfStats().samples;
			t.retried += v.vcfStats().retried;
			t.failed += v.vcfStats().failed;
		}
		return t;
	}

private:
	struct VoiceState {
		bool gate = false, awake = false;
		int note = 60;          // the key the voice plays (the glide's target)
		double key = 60;        // the glide's present key (semitones)
		uint64_t age = 0;       // when it was last given a note
		int lastNote = -1;      // POLY-2: the note it played last
		Env env1, env2;
		double lfoAmp = 0, lfoTime = 0; // LFO-1 delay (per voice, from its note-on)
		double offset1 = 0, offset2 = 0; // residual tuning after the Computune (cents)
		double detune = 0;      // unison detune (cents)
		// the S/H outputs: targets set per scan, smoothed per sample
		double tPitch1 = 0, tPitch2 = 0, tCut = 0, tVca = 0, tPw = 0, tXmod = 0;
		double pitch1 = 0, pitch2 = 0, cut = 0, vca = 0, pw = 0, xmod = 0;
		int quiet = 0;
		bool fresh = false; // woken: the S/H outputs start at the first scan's values
	};

	// The Computune leaves each VCO a little off: a fixed spread of a few cents (assumed, docs/circuit.md).
	static constexpr double kVcoErr[kVoices][2] = {{0.8, -1.1}, {-0.6, 0.9}, {1.2, 0.2}, {-1.0, -0.4}, {0.3, 1.3}, {-0.2, -0.9}};
	// Unison detune spread per voice (fraction of the DETUNE knob's +-50 cents).
	static constexpr double kDetune[kVoices] = {0.0, 1.0, -1.0, 0.6, -0.6, 0.3};

	// ---- MIDI and key assign ----------------------------------------------------------------------------------
	void midi(const Event &e)
	{
		const int st = e.b[0] & 0xF0;
		if (st == 0x90 && e.b[2] > 0)
			keyOn(e.b[1]);
		else if (st == 0x80 || (st == 0x90 && e.b[2] == 0))
			keyOff(e.b[1]);
		else if (st == 0xE0)
			m_bend = ((int(e.b[2]) << 7 | e.b[1]) - 8192) / 8192.0;
		else if (st == 0xB0) {
			if (e.b[1] == 1)
				m_wheel = e.b[2] / 127.0;
			else if (e.b[1] == 64) {
				m_sustain = e.b[2] >= 64;
				if (!m_sustain && !patch.hold)
					releaseUnheld();
			} else if (e.b[1] == 120 || e.b[1] == 123)
				allNotesOff();
		}
	}

	bool holding() const { return m_sustain || patch.hold; }

	// The physical keys (in press order) and the keys the assign layer sees (the same, plus held ones).
	void keyOn(int note)
	{
		removeKey(m_phys, m_nPhys, note);
		if (m_nPhys < 32)
			m_phys[m_nPhys++] = note;
		if (patch.arpMode != kArpOff) {
			// a new chord after all keys were up replaces a held one (HOLD with the arpeggio, manual p.12)
			if (holding() && m_nPhys == 1)
				m_arpN = 0;
			addArp(note);
			return;
		}
		if (holding() && m_nPhys == 1 && m_nKeys > 0 && patch.assign != kPoly1 && patch.assign != kPoly2)
			m_nKeys = 0;
		removeKey(m_keys, m_nKeys, note);
		if (m_nKeys < 32)
			m_keys[m_nKeys++] = note;
		assignOn(note);
	}

	void keyOff(int note)
	{
		removeKey(m_phys, m_nPhys, note);
		if (patch.arpMode != kArpOff) {
			if (!holding())
				removeArp(note);
			return;
		}
		if (holding())
			return;
		removeKey(m_keys, m_nKeys, note);
		assignOff(note);
	}

	void releaseUnheld()
	{
		if (patch.arpMode != kArpOff) {
			m_arpN = 0;
			for (int i = 0; i < m_nPhys; ++i)
				addArp(m_phys[i]);
			return;
		}
		// every key not physically down is let go
		int keep[32], nk = 0;
		for (int i = 0; i < m_nKeys; ++i) {
			bool down = false;
			for (int j = 0; j < m_nPhys; ++j)
				down = down || m_phys[j] == m_keys[i];
			if (down)
				keep[nk++] = m_keys[i];
		}
		int gone[32], ng = 0;
		for (int i = 0; i < m_nKeys; ++i) {
			bool kept = false;
			for (int j = 0; j < nk; ++j)
				kept = kept || keep[j] == m_keys[i];
			if (!kept)
				gone[ng++] = m_keys[i];
		}
		m_nKeys = nk;
		std::memcpy(m_keys, keep, sizeof(int) * size_t(nk));
		for (int i = 0; i < ng; ++i)
			assignOff(gone[i]);
	}

	static void removeKey(int *list, int &n, int note)
	{
		int k = 0;
		for (int i = 0; i < n; ++i)
			if (list[i] != note)
				list[k++] = list[i];
		n = k;
	}

	void trigger(int v, int note, bool retrig)
	{
		VoiceState &s = m_vs[v];
		const bool wasOn = s.gate;
		if (patch.glide == kGlideOff || (!wasOn && s.env2.stage == Env::kIdle && !m_everPlayed[v]))
			s.key = note;
		m_everPlayed[v] = true;
		s.note = note;
		s.lastNote = note;
		s.gate = true;
		s.age = ++m_clock;
		if (!s.awake) {
			m_voices[v].reset();
			s.awake = true;
			s.quiet = 0;
			s.fresh = true;
		}
		if (retrig || !wasOn) {
			s.env1.gateOn();
			s.env2.gateOn();
			s.lfoTime = 0;
			s.lfoAmp = patch.lfoDelay > 0 ? 0 : 1;
		}
	}

	void releaseVoice(int v)
	{
		m_vs[v].gate = false;
		m_vs[v].env1.gateOff();
		m_vs[v].env2.gateOff();
	}

	void assignOn(int note)
	{
		switch (patch.assign) {
		case kSolo:
			trigger(0, note, false);
			for (int v = 1; v < kVoices; ++v)
				if (m_vs[v].gate)
					releaseVoice(v);
			break;
		case kSoloUnison:
			for (int v = 0; v < kVoices; ++v)
				trigger(v, note, false);
			break;
		case kUnison:
			redistribute();
			break;
		default:
			polyOn(note);
		}
	}

	void assignOff(int note)
	{
		switch (patch.assign) {
		case kSolo:
		case kSoloUnison: {
			const int n = patch.assign == kSolo ? 1 : kVoices;
			if (m_nKeys > 0) { // last-note priority: back to the key pressed before (legato)
				for (int v = 0; v < n; ++v)
					if (m_vs[v].gate && m_vs[v].note == note)
						trigger(v, m_keys[m_nKeys - 1], false);
			} else
				for (int v = 0; v < n; ++v)
					releaseVoice(v);
			break;
		}
		case kUnison:
			redistribute();
			break;
		default:
			for (int v = 0; v < kVoices; ++v)
				if (m_vs[v].gate && m_vs[v].note == note)
					releaseVoice(v);
		}
	}

	// UNISON (owner's manual p.9): 1 key 6 voices, 2 keys 3 each, 3 keys 2 each, 4-6 keys 1 each (the latest six).
	void redistribute()
	{
		const int k = std::min(m_nKeys, kVoices);
		const int per = k == 0 ? 0 : (k == 1 ? 6 : k == 2 ? 3 : k == 3 ? 2 : 1);
		for (int v = 0; v < kVoices; ++v) {
			const int slot = per ? v / per : k;
			if (slot < k) {
				const int note = m_keys[m_nKeys - k + slot];
				if (!m_vs[v].gate || m_vs[v].note != note)
					trigger(v, note, true);
			} else if (m_vs[v].gate)
				releaseVoice(v);
		}
	}

	// POLY-1: the voices in turn, the next free one after the last given (releases overlap); POLY-2: the free voice
	// that last played this key, else the lowest free one. With none free, the oldest is taken.
	void polyOn(int note)
	{
		for (int v = 0; v < kVoices; ++v)
			if (m_vs[v].gate && m_vs[v].note == note) {
				trigger(v, note, true);
				return;
			}
		int pick = -1;
		if (patch.assign == kPoly2) {
			for (int v = 0; v < kVoices && pick < 0; ++v)
				if (!m_vs[v].gate && m_vs[v].lastNote == note)
					pick = v;
			for (int v = 0; v < kVoices && pick < 0; ++v)
				if (!m_vs[v].gate)
					pick = v;
		} else {
			for (int k = 1; k <= kVoices && pick < 0; ++k) {
				const int v = (m_rr + k) % kVoices;
				if (!m_vs[v].gate)
					pick = v;
			}
		}
		if (pick < 0) {
			uint64_t oldest = UINT64_MAX;
			for (int v = 0; v < kVoices; ++v)
				if (m_vs[v].age < oldest) {
					oldest = m_vs[v].age;
					pick = v;
				}
		}
		m_rr = pick;
		trigger(pick, note, true);
	}

	// ---- arpeggio (owner's manual p.10-11): the held keys in pitch order over 1-4 octaves -------------------------
	void addArp(int note)
	{
		for (int i = 0; i < m_arpN; ++i)
			if (m_arp[i] == note)
				return;
		if (m_arpN >= 32)
			return;
		int i = m_arpN++;
		while (i > 0 && m_arp[i - 1] > note) {
			m_arp[i] = m_arp[i - 1];
			--i;
		}
		m_arp[i] = note;
		if (m_arpN == 1) {
			m_arpStep = -1;
			m_arpPhase = 1.0; // the first note at once
		}
	}
	void removeArp(int note)
	{
		removeKey(m_arp, m_arpN, note);
	}

	int arpNote(int step) const
	{
		const int len = m_arpN * std::max(1, patch.arpRange);
		int idx = 0;
		switch (patch.arpMode) {
		case kArpUp:
			idx = step % len;
			break;
		case kArpDown:
			idx = len - 1 - step % len;
			break;
		case kArpUpDown:
		case kArpDownUp: {
			const int cyc = std::max(1, 2 * len - 2);
			int k = len > 1 ? step % cyc : 0;
			if (patch.arpMode == kArpDownUp)
				k = (k + len - 1) % cyc;
			idx = k < len ? k : cyc - k;
			break;
		}
		default:
			break;
		}
		return m_arp[idx % m_arpN] + 12 * (idx / m_arpN);
	}

	void arpTick()
	{
		if (patch.arpMode == kArpOff) {
			if (m_arpPlaying >= 0) {
				assignOff(m_arpPlaying);
				m_arpPlaying = -1;
			}
			return;
		}
		if (m_arpN == 0) {
			if (m_arpPlaying >= 0) {
				removeKey(m_keys, m_nKeys, m_arpPlaying);
				assignOff(m_arpPlaying);
				m_arpPlaying = -1;
			}
			return;
		}
		// RATE 1-25 Hz (manual p.38), or a division of the host's tempo
		static constexpr double kDivBeats[] = {1, 0.5, 1.0 / 3, 0.25, 1.0 / 6, 0.125};
		double hz = 1.0 * std::exp(patch.arpRate * std::log(25.0));
		if (patch.arpSync > 0 && m_bpm > 0)
			hz = m_bpm / 60.0 / kDivBeats[std::min(patch.arpSync, 6) - 1];
		m_arpPhase += hz / m_fs;
		if (m_arpPlaying >= 0 && m_arpPhase >= 0.5 && m_arpGateOpen) { // gate: half a step
			removeKey(m_keys, m_nKeys, m_arpPlaying);
			assignOff(m_arpPlaying);
			m_arpGateOpen = false;
		}
		if (m_arpPhase >= 1.0) {
			m_arpPhase -= std::floor(m_arpPhase);
			++m_arpStep;
			if (m_arpPlaying >= 0 && m_arpGateOpen) {
				removeKey(m_keys, m_nKeys, m_arpPlaying);
				assignOff(m_arpPlaying);
			}
			const int note = std::min(127, arpNote(m_arpStep));
			m_arpPlaying = note;
			m_arpGateOpen = true;
			removeKey(m_keys, m_nKeys, note);
			m_keys[m_nKeys++] = note;
			assignOn(note);
			// SOLO modes are legato; the arpeggio retriggers each step
			if (patch.assign == kSolo || patch.assign == kSoloUnison)
				for (int v = 0; v < (patch.assign == kSolo ? 1 : kVoices); ++v) {
					m_vs[v].env1.gateOn();
					m_vs[v].env2.gateOn();
				}
		}
	}

	// ---- the S/H scan: envelopes, glide, LFO delay and the control voltages' targets -----------------------------
	void scan()
	{
		const Patch &p = patch;
		const double dt = double(m_scanLen) / m_fs;
		// LFO-2 (the bender's MOD, here the mod wheel): RISE 50 ms - 1 s to full (manual p.38)
		const double rise = 0.05 * std::exp(p.lfo2Rise * std::log(20.0));
		const double want2 = p.lfo2Trig ? 1.0 : m_wheel; // the LFO-2 button, or the mod wheel as the lever's push
		if (want2 > m_lfo2Amp)
			m_lfo2Amp = std::min(want2, m_lfo2Amp + dt / rise);
		else
			m_lfo2Amp = want2;
		for (int v = 0; v < kVoices; ++v) {
			VoiceState &s = m_vs[v];
			if (!s.awake)
				continue;
			// glide: TIME 0 - 1.6 s per octave (manual p.39)
			if (p.glide != kGlideOff && p.glideTime > 0) {
				const double rate = 12.0 / (1.6 * p.glideTime) * dt; // semitones per scan
				if (s.key < s.note)
					s.key = std::min(double(s.note), s.key + rate);
				else
					s.key = std::max(double(s.note), s.key - rate);
			} else
				s.key = s.note;
			const double key = p.glide == kGlissando ? std::round(s.key) : s.key;
			// KEY FOLLOW: higher keys, shorter times (at 10: halved per octave above C4)
			const double kf1 = std::exp2(-p.e1kf * 1.2 * (key - 60) / 12.0);
			const double kf2 = std::exp2(-p.e2kf * 1.2 * (key - 60) / 12.0);
			s.env1.tick(p.e1a, p.e1d, p.e1s, p.e1r, kf1, dt);
			s.env2.tick(p.e2a, p.e2d, p.e2s, p.e2r, kf2, dt);
			// LFO-1 DELAY 0-2 s from the note: off for the first half, then fading in
			s.lfoTime += dt;
			const double delay = 2.0 * p.lfoDelay;
			s.lfoAmp = delay <= 0 ? 1 : std::clamp((s.lfoTime - 0.5 * delay) / (0.5 * delay), 0.0, 1.0);
			const double e1 = p.env1Invert ? -s.env1.level : s.env1.level;
			const double e2 = s.env2.level;
			// VCO CVs (octaves from C4 at 8'): key, range, ENV-1 (VCO MOD ENV, 5 octaves), tuning
			const double base = (key - 60) / 12.0 + p.masterTune / 1200.0;
			const double envMod = 5.0 * p.vcoModEnv * p.vcoModEnv * e1;
			s.tPitch1 = base + p.vco1Range / 12.0 + (p.vcoModTo1 ? envMod : 0) + (s.offset1 + s.detune) / 1200.0;
			double r2;
			if (p.vco2Range == 0)
				r2 = -100; // LOW: handled in sample()
			else if (p.vco2Range >= 50)
				r2 = 4.0;  // HIGH: 0.5'
			else
				r2 = (p.vco2Range - 25) / 12.0;
			s.tPitch2 = base + r2 + (p.vcoModTo2 ? envMod : 0) + (s.offset2 + s.detune + p.vco2Tune) / 1200.0;
			// VCF CV (octaves above 5 Hz): FREQ (5 Hz - 30 kHz), ENV (10 octaves), KYBD (0-120 % from the bottom C)
			const double envV = p.vcfEnvSrc == 0 ? e1 : e2;
			s.tCut = p.vcfFreq * std::log2(30000.0 / 5.0) + 10.0 * p.vcfEnv * envV + 1.2 * p.vcfKybd * (key - 36) / 12.0;
			s.tVca = e2;
			// PWM: PW 50 % - 0 %, plus PWM from ENV-1 (the LFO part is added per sample)
			s.tPw = p.pw + (p.pwmSrc == 0 ? p.pwm * e1 : 0);
			// X-MOD: MANUAL + ENV-1
			s.tXmod = p.xmodManual + p.xmodEnv * e1;
			if (!s.gate && s.env2.stage == Env::kIdle && s.env1.stage == Env::kIdle) {
				if (++s.quiet > int(0.1 / kScan)) // asleep after 100 ms of silence
					s.awake = false;
			} else
				s.quiet = 0;
			if (p.assign == kUnison || p.assign == kSoloUnison)
				s.detune = 50.0 * p.detune * kDetune[v];
			else
				s.detune = 0;
			if (s.fresh) {
				s.fresh = false;
				s.pitch1 = s.tPitch1;
				s.pitch2 = s.tPitch2;
				s.cut = s.tCut;
				s.pw = s.tPw;
				s.xmod = s.tXmod;
				s.vca = 0;
			}
		}
	}

	static constexpr double kResOct = 5.1, kResOnset = 0.95;
	static double resDamp(double r)
	{
		const double on = std::exp2(-kResOct * kResOnset), a = Vcf::kDampMax / (1 - on);
		return a * (std::exp2(-kResOct * r) - on);
	}

	// ---- LFO-1 (one for all voices) --------------------------------------------------------------------------------
	double lfo1()
	{
		const Patch &p = patch;
		if (p.lfoWave == kLfoRandom) {
			const double hz = 0.04 * std::exp(p.lfoRate * std::log(400.0 / 0.04)); // RANDOM 0.04-400 Hz
			m_lfoPh += hz / m_fs;
			if (m_lfoPh >= 1) {
				m_lfoPh -= std::floor(m_lfoPh);
				m_lfoRnd ^= m_lfoRnd << 13;
				m_lfoRnd ^= m_lfoRnd >> 17;
				m_lfoRnd ^= m_lfoRnd << 5;
				m_lfoHold = double(m_lfoRnd) * (2.0 / 4294967295.0) - 1;
			}
			return m_lfoHold;
		}
		const double hz = 0.04 * std::exp(p.lfoRate * std::log(100.0 / 0.04)); // 0.04-100 Hz
		m_lfoPh += hz / m_fs;
		m_lfoPh -= std::floor(m_lfoPh);
		switch (p.lfoWave) {
		case kLfoSaw:
			return 1 - 2 * m_lfoPh; // the panel's falling ramp
		case kLfoSquare:
			return m_lfoPh < 0.5 ? 1 : -1;
		default:
			return m_lfoPh < 0.5 ? 4 * m_lfoPh - 1 : 3 - 4 * m_lfoPh;
		}
	}

	// ---- one host sample ---------------------------------------------------------------------------------------
	float sample()
	{
		const Patch &p = patch;
		const double lfo = lfo1();
		// LFO-2: a sine, RATE 1-10 Hz
		m_lfo2Ph += std::exp(p.lfo2Rate * std::log(10.0)) / m_fs;
		m_lfo2Ph -= std::floor(m_lfo2Ph);
		const double lfo2 = std::sin(2 * M_PI * m_lfo2Ph) * m_lfo2Amp;
		// BENDER: VCO +-1 octave (WIDE: more than 3), VCF +-5 octaves; LFO-2: VCO 100 cents, VCF 4 octaves
		const double bend = std::clamp(m_bend + p.bendLever, -1.0, 1.0);
		const double bendOct = bend * p.bendVco * (p.bendWide ? 3.5 : 1.0) + lfo2 * p.lfo2Vco * (100.0 / 1200.0);
		const double cutMod = bend * p.bendVcf * 5.0 + lfo2 * p.lfo2Vcf * 4.0;
		// the master VCA (uPC1252H2, common to a module board): ENV-2 LEVEL over 60 dB, VCA LFO
		const double lvl = p.vcaLevel <= 0 ? 0 : std::exp((p.vcaLevel - 1) * 60.0 / 20.0 * 2.302585093);
		const double master = lvl * (1 - p.vcaLfo * 0.5 * (1 - lfo)) * m_outGain * p.volume * p.volume; // VOLUME: an audio taper
		// RESONANCE: the damping cell's current falls exponentially with the CV (R68A 130k into the IR3109's expo
		// input with the 1.2k posistor: 9.1 mV per volt, 18 mV per octave, 5.1 octaves over a 10 V CV; docs/circuit.md).
		// The two ends are set by trimmer VR9, so assumed: kDampMax at 0, the edge of oscillation at 9.5.
		const double damp = resDamp(p.vcfRes);
		const double lfoOct = 5.0 * p.vcoModLfo * p.vcoModLfo * lfo * 1.0;
		const double pwLfo = p.pwmSrc == 1 ? p.pwm * 0.5 * (lfo + 1) : 0;
		VoiceWaves w;
		w.tri1 = p.v1Tri;
		w.saw1 = p.v1Saw;
		w.pulse1 = p.v1Pulse;
		w.square1 = p.v1Square;
		w.tri2 = p.v2Tri;
		w.saw2 = p.v2Saw;
		w.pulse2 = p.v2Pulse;
		w.noise2 = p.v2Noise;
		w.sync = p.sync;
		w.vcfMode = p.vcfMode;
		float acc[2] = {0, 0};
		for (int v = 0; v < kVoices; ++v) {
			VoiceState &s = m_vs[v];
			if (!s.awake)
				continue;
			// the S/H outputs settle towards the scan's values
			s.pitch1 += (s.tPitch1 - s.pitch1) * m_shK;
			s.pitch2 += (s.tPitch2 - s.pitch2) * m_shK;
			s.cut += (s.tCut - s.cut) * m_shK;
			s.vca += (s.tVca - s.vca) * m_shK;
			s.pw += (s.tPw - s.pw) * m_shK;
			s.xmod += (s.tXmod - s.xmod) * m_shK;
			VoiceCv cv;
			const double lfoV = lfo * s.lfoAmp;
			const double vm = lfoOct * s.lfoAmp;
			cv.hz1 = 261.6256 * fastExp((s.pitch1 + (p.vcoModTo1 ? vm : 0) + (p.bendTo1 ? bendOct : 0)) * 0.6931471805599453);
			if (p.vco2Range == 0) // LOW: 1.5 - 50 Hz over the keyboard (manual p.38)
				cv.hz2 = 1.5 * fastExp(((s.key - 36) / 12.0 + (p.vcoModTo2 ? vm : 0)) * 0.6931471805599453);
			else
				cv.hz2 = 261.6256 * fastExp((s.pitch2 + (p.vcoModTo2 ? vm : 0) + (p.bendTo2 ? bendOct : 0)) * 0.6931471805599453);
			const double pwT = std::clamp(s.pw + pwLfo * s.lfoAmp, 0.0, 1.0);
			cv.width1 = cv.width2 = 0.5 * (1 - pwT);
			cv.xmod = std::clamp(s.xmod, 0.0, 1.0);
			cv.mix = p.mix;
			const double cut = s.cut + p.vcfLfo * 5.0 * lfoV + cutMod;
			cv.iAbc = std::min(m_i5 * fastExp(cut * 0.6931471805599453), m_iMax);
			cv.damp = damp;
			cv.vca = std::max(0.0, s.vca);
			Voice &vo = m_voices[v];
			vo.setControl(cv);
			for (int k = 0; k < m_os; ++k)
				acc[k] += float(vo.tick(cv, w));
		}
		const float y = m_os == 2 ? m_hb.decimate(acc[0], acc[1]) : acc[0];
		return float(y * master);
	}

	double m_fs = 48000, m_fsv = 96000;
	int m_os = 2;
	Voice m_voices[kVoices];
	VoiceState m_vs[kVoices];
	bool m_everPlayed[kVoices] = {};
	HalfBand m_hb;
	int m_scanLen = 125, m_scanPos = 0;
	double m_shK = 0.02;
	uint64_t m_clock = 0;
	int m_rr = kVoices - 1;
	int m_keys[32] = {}, m_nKeys = 0;  // what the assign layer holds
	int m_phys[32] = {}, m_nPhys = 0;  // the keys physically down
	bool m_sustain = false;
	double m_bend = 0, m_wheel = 0, m_lfo2Amp = 0, m_lfo2Ph = 0;
	double m_lfoPh = 0, m_lfoHold = 0;
	uint32_t m_lfoRnd = 0x1234567;
	int m_arp[32] = {}, m_arpN = 0, m_arpStep = -1, m_arpPlaying = -1;
	double m_arpPhase = 0;
	bool m_arpGateOpen = false;
	double m_bpm = 120, m_ppq = 0;
	bool m_playing = false;
	// The VCF's expo converter: the I_ABC for 5 Hz, and the chip's ceiling (about 1 mA)
	const double m_i5 = Vcf::iAbcFor(5.0), m_iMax = 1.0e-3;
	// Output scaling (docs/circuit.md): a single voice's saw, filter open, about -12 dBFS.
	double m_outGain = 0.35;
};

} // namespace jp6
