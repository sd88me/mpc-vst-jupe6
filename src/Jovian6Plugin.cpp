// Jupe-6: a circuit-modelled six-voice analog polysynth after the Roland Jupiter-6 (JP-6), as an MPC instrument (Akai
// MPC Plugin SDK 1.1). The voice board is solved as circuits from the JP-6 Service Notes (src/jp6/: CEM3340 VCOs, BA662
// mixer, the IR3109 two-section VCF, CEM3360 VCA); the CPU board's work (assign modes, arpeggio, envelopes, LFOs, the
// S/H scan) is rebuilt from the manuals (docs/circuit.md). Not affiliated with Roland.
//
// Parameter order is frozen in params.lock (index = VST parameter = skin binding): append only.
//
// Presets (as Mono-101): the MPC's PRESET menu lists "Init", the factory presets (src/jp6/presets_factory.h), then 32 user
// presets "U01 ..". SAVE PRESET opens the drawn naming keyboard (kb_open = 1) on the picked preset's name and takes the sound
// as it is then; SAVE stores it in the first free slot, DELETE PRESET empties the picked user preset. Kept in
// <plugin folder>/jovian6-presets.txt, shared by every project. A preset holds every sound parameter but QUALITY, VOLUME and
// MASTER TUNE. The host re-picks the saved program after a project load: ignored for 2 s after a state load, and a re-pick of
// the current program is always ignored, so edits are kept. A drawn key's repeat within 250 ms is ignored.
#include "mpc_plugin.h"

#include "jp6/engine.h"
#include "jp6/presets_factory.h"
#include <dirent.h>
#include <strings.h>
#include <sys/stat.h>
#include <ctime>

#include <atomic>
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <initializer_list>
#include <vector>

#if defined(__aarch64__)
#include <cstdint>
#endif

#ifndef JOV6_NAME
#define JOV6_NAME "Jupe-6"
#endif
#ifndef JOV6_UID
#define JOV6_UID 'J', 'v', '6', '1'
#endif

namespace {

enum ParamIndex {
	kLfoRate = 0, // parameter 0: the host nudges it on every prepare, harmless here
	kLfoDelay,
	kLfoWave,
	kVcoModLfo,
	kVcoModEnv,
	kVcoModTo1,
	kVcoModTo2,
	kPw,
	kPwm,
	kPwmSrc,
	kXmodManual,
	kXmodEnv,
	kVco1Range,
	kV1Tri,
	kV1Saw,
	kV1Pulse,
	kV1Square,
	kSync12,     // SYNC: the two arrow buttons, at most one lit (VCO-1 -> VCO-2, VCO-2 -> VCO-1)
	kSync21,
	kVco2Range,
	kVco2Tune,
	kV2Tri,
	kV2Saw,
	kV2Pulse,
	kV2Noise,
	kMix,
	kVcfHpf,     // VCF MODE: HPF, LPF; both lit = BPF; never both dark
	kVcfLpf,
	kVcfFreq,
	kVcfRes,
	kVcfEnvSrc,
	kVcfEnv,
	kVcfLfo,
	kVcfKybd,
	kVcaLevel,
	kVcaLfo,
	kEnv1Pol,
	kE1A,
	kE1D,
	kE1S,
	kE1R,
	kE1Kf,
	kE2A,
	kE2D,
	kE2S,
	kE2R,
	kE2Kf,
	kGlideTime,
	kGlidePorta, // GLIDE: PORTAMENTO, GLISSANDO, at most one lit
	kGlideGliss,
	kArpUp,      // ARPEGGIO: UP, DOWN; both lit = up & down (or down & up, by the order pressed)
	kArpDown,
	kArpRange,
	kArpRate,
	kArpSync,
	kSolo,       // ASSIGN: SOLO, UNISON (together: solo unison), POLY-1, POLY-2; never all dark
	kUnison,
	kPoly1,
	kPoly2,
	kDetune,
	kHold,
	kBendVco,
	kBendVcf,
	kBendTo1,
	kBendTo2,
	kBendWide,
	kLfo2Vco,
	kLfo2Vcf,
	kLfo2Rate,
	kLfo2Rise,
	kLfo2Trig,   // the LFO-2 trigger: LFO-2 rises in and runs while it is held (the skin returns it to 0 when the finger lifts)
	kBendLever,  // the bender lever on screen (adds to MIDI pitch bend)
	kVolume,
	kMasterTune,
	kQuality,
	kFavAdd,     // the presets' controls (local: never reach the engine) from here to kLocalEnd
	kFavDel,
	kFavName,    // the name being typed: a counter the plugin bumps; its text is the name
	kKbOpen,     // the drawn keyboard is showing (set by the plugin only)
	kKbFirst,    // the keys: kKbChars, then space, delete, shift, cancel, save
};

constexpr char kKbChars[] = "1234567890QWERTYUIOPASDFGHJKLZXCVBNM-";
constexpr int kKbCount = int(sizeof kKbChars - 1) + 5;
constexpr int kLocalEnd = kKbFirst + kKbCount;
// New parameters are appended after the keyboard (params.lock is append only).
enum ParamIndex2 {
	kArpRangeStep = kLocalEnd, // the ARPEGGIO RANGE button: each press steps 1 -> 2 -> 3 -> 4 -> 1 (momentary, local)
	kNumParamsE
};
constexpr int kNumParams = kNumParamsE;
constexpr bool isSynth(int i) { return i < kFavAdd; }
constexpr int kFavSlots = 32, kFavNameMax = 20; // the MPC shows 24 characters of a program name; "U01 " takes 4
constexpr int kNumFactory = 1 + jp6::kNumFactoryPresets; // Init, then the factory bank

long long nowMs()
{
	return std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

thread_local int t_pushing = -1; // the parameter the worker is telling the host about right now (its echo is ignored)

// QUALITY: HQ (the voices at 2x the host rate), AUTO (ECO on Gen1, HQ on Gen2), ECO (the voices at the host rate).
enum Quality { kHq = 0, kAuto, kEco };

constexpr bool kGen1 =
#if defined(__arm__) && !defined(__aarch64__)
	true;
#else
	false;
#endif

constexpr int kMaxEvents = 512;

// Flush denormals to zero while rendering on aarch64 (Gen1's NEON does it by itself).
struct DenormalGuard {
#if defined(__aarch64__)
	uint64_t saved;
	DenormalGuard()
	{
		asm volatile("mrs %0, fpcr" : "=r"(saved));
		asm volatile("msr fpcr, %0" ::"r"(saved | (1ull << 24)));
	}
	~DenormalGuard() { asm volatile("msr fpcr, %0" ::"r"(saved)); }
#endif
};

} // namespace

class Jovian6Plugin : public mpc::Plugin {
public:
	Jovian6Plugin() : mpc::Plugin(makeInfo())
	{
		// Sliders and knobs as the panel prints them, 0-10 (the engine takes travel 0-1).
		auto slider = [this](const char *id, const char *name, float def) {
			addParam(mpc::floatParam(id, name, 0.0f, 10.0f, def * 10.0f, "", 1));
		};
		auto onOff = [this](const char *id, const char *name, int def) { addParam(mpc::choiceParam(id, name, {"Off", "On"}, def)); };
		// LFO-1
		slider("lfo1_rate", "LFO-1 Rate", 0.5f);
		slider("lfo1_delay", "LFO-1 Delay", 0.0f);
		addParam(mpc::choiceParam("lfo1_wave", "LFO-1 Wave", {"Triangle", "Saw", "Square", "Random"}, 0));
		// VCO MOD
		slider("vcomod_lfo", "VCO Mod LFO", 0.0f);
		slider("vcomod_env", "VCO Mod Env-1", 0.0f);
		onOff("vcomod_vco1", "VCO Mod to VCO-1", 1);
		onOff("vcomod_vco2", "VCO Mod to VCO-2", 1);
		// PWM
		slider("pw", "PW", 0.0f);
		slider("pwm", "PWM", 0.0f);
		addParam(mpc::choiceParam("pwm_src", "PWM Source", {"Env-1", "LFO"}, 1));
		// VCO-1
		slider("xmod_manual", "Cross Mod", 0.0f);
		slider("xmod_env", "Cross Mod Env-1", 0.0f);
		addParam(mpc::choiceParam("vco1_range", "VCO-1 Range", rangeNames(false), 24));
		onOff("vco1_tri", "VCO-1 Triangle", 0);
		onOff("vco1_saw", "VCO-1 Saw", 1);
		onOff("vco1_pulse", "VCO-1 Pulse", 0);
		onOff("vco1_square", "VCO-1 Square", 0);
		onOff("sync_12", "Sync 1>2", 0);
		onOff("sync_21", "Sync 2>1", 0);
		// VCO-2
		addParam(mpc::choiceParam("vco2_range", "VCO-2 Range", rangeNames(true), 25));
		addParam(mpc::floatParam("vco2_tune", "VCO-2 Tune", -50.0f, 50.0f, 0.0f, "ct", 0));
		onOff("vco2_tri", "VCO-2 Triangle", 0);
		onOff("vco2_saw", "VCO-2 Saw", 1);
		onOff("vco2_pulse", "VCO-2 Pulse", 0);
		onOff("vco2_noise", "VCO-2 Noise", 0);
		// MIXER, VCF, VCA
		slider("mix", "Mix", 0.0f);
		onOff("vcf_hpf", "VCF HPF", 0);
		onOff("vcf_lpf", "VCF LPF", 1);
		slider("vcf_freq", "VCF Freq", 1.0f);
		slider("vcf_res", "VCF Res", 0.0f);
		addParam(mpc::choiceParam("vcf_env_src", "VCF Env Source", {"Env-1", "Env-2"}, 1));
		slider("vcf_env", "VCF Env", 0.0f);
		slider("vcf_lfo", "VCF LFO", 0.0f);
		slider("vcf_kybd", "VCF Kybd", 0.5f);
		slider("vca_level", "VCA Env-2 Level", 1.0f);
		slider("vca_lfo", "VCA LFO", 0.0f);
		// ENV-1, ENV-2
		addParam(mpc::choiceParam("env1_pol", "Env-1 Polarity", {"Normal", "Inverted"}, 0));
		slider("env1_a", "Env-1 Attack", 0.0f);
		slider("env1_d", "Env-1 Decay", 0.5f);
		slider("env1_s", "Env-1 Sustain", 0.5f);
		slider("env1_r", "Env-1 Release", 0.3f);
		slider("env1_kf", "Env-1 Key Follow", 0.0f);
		slider("env2_a", "Env-2 Attack", 0.0f);
		slider("env2_d", "Env-2 Decay", 0.5f);
		slider("env2_s", "Env-2 Sustain", 1.0f);
		slider("env2_r", "Env-2 Release", 0.3f);
		slider("env2_kf", "Env-2 Key Follow", 0.0f);
		// the performance controls: GLIDE, ARPEGGIO, ASSIGN, BENDER, LFO-2
		slider("glide_time", "Glide Time", 0.3f);
		onOff("glide_porta", "Portamento", 0);
		onOff("glide_gliss", "Glissando", 0);
		onOff("arp_up", "Arp Up", 0);
		onOff("arp_down", "Arp Down", 0);
		addParam(mpc::choiceParam("arp_range", "Arp Range", {"1", "2", "3", "4"}, 0));
		slider("arp_rate", "Arp Rate", 0.5f);
		addParam(mpc::choiceParam("arp_sync", "Arp Sync", {"Free", "1/4", "1/8", "1/8T", "1/16", "1/16T", "1/32"}, 0));
		onOff("solo", "Solo", 0);
		onOff("unison", "Unison", 0);
		onOff("poly1", "Poly-1", 1);
		onOff("poly2", "Poly-2", 0);
		slider("detune", "Unison Detune", 0.3f);
		onOff("hold", "Hold", 0);
		slider("bend_vco", "Bend VCO", 0.2f);
		slider("bend_vcf", "Bend VCF", 0.0f);
		onOff("bend_vco1", "Bend VCO-1", 1);
		onOff("bend_vco2", "Bend VCO-2", 1);
		onOff("bend_wide", "Bend Wide", 0);
		slider("lfo2_vco", "LFO-2 VCO", 0.3f);
		slider("lfo2_vcf", "LFO-2 VCF", 0.0f);
		slider("lfo2_rate", "LFO-2 Rate", 0.5f);
		slider("lfo2_rise", "LFO-2 Rise", 0.3f);
		addParam(mpc::floatParam("lfo2_trig", "LFO-2", 0.0f, 1.0f, 0.0f, "", 2)); // a touch strip: any touch > 0, back to 0 when the finger lifts
		addParam(mpc::floatParam("bend_lever", "Bender", -1.0f, 1.0f, 0.0f, "", 2));
		slider("volume", "Volume", 0.7f);
		addParam(mpc::floatParam("master_tune", "Master Tune", -50.0f, 50.0f, 0.0f, "ct", 0));
		addParam(mpc::choiceParam("quality", "Quality", {"HQ", "Auto", "ECO"}, 1));
		auto local = [this](mpc::Param p) {
			p.automatable = false;
			addParam(p);
		};
		local(mpc::intParam("fav_add", "Save Preset", 0, 1, 0));
		local(mpc::intParam("fav_del", "Delete Preset", 0, 1, 0));
		local(mpc::intParam("fav_name", "Preset Name", 0, 1023, 0));
		local(mpc::intParam("kb_open", "Keyboard", 0, 1, 0));
		std::string ids[kKbCount], names[kKbCount]; // not static: a function-local static std::string segfaults at dlclose
		const char *extra[5][2] = {{"kb_space", "Key Space"}, {"kb_bksp", "Key Delete"}, {"kb_shift", "Key Shift"},
		                           {"kb_cancel", "Key Cancel"}, {"kb_save", "Key Save"}};
		for (int k = 0; k < kKbCount; ++k) {
			const int nchars = int(sizeof kKbChars - 1);
			if (k < nchars) {
				const char c = kKbChars[k];
				ids[k] = c == '-' ? std::string("kb_dash") : std::string("kb_") + char(c >= 'A' && c <= 'Z' ? c - 'A' + 'a' : c);
				names[k] = std::string("Key ") + c;
			} else {
				ids[k] = extra[k - nchars][0];
				names[k] = extra[k - nchars][1];
			}
			local(mpc::intParam(ids[k].c_str(), names[k].c_str(), 0, 1, 0));
		}
		local(mpc::intParam("arp_range_step", "Arp Range Step", 0, 1, 0));
		addProgram("Init", {});
		for (int i = 0; i < jp6::kNumFactoryPresets; ++i)
			addProgram(jp6::kFactoryPresets[i].name, {});
		for (int i = 0; i < kFavSlots; ++i)
			addProgram("", {});
		for (int i = 0; i < kNumParams; ++i)
			defaults_.push_back(get(i));
		for (int i = 0; i < jp6::kNumFactoryPresets; ++i) {
			std::vector<float> v = defaults_;
			std::string body = jp6::kFactoryPresets[i].values;
			parseValues(&body[0], v);
			factory_.push_back(v);
		}
		favFile_ = mpc::detail::computePluginFolder() + "/jovian6-presets.txt";
		loadFavs();
		worker_ = std::thread(&Jovian6Plugin::workerMain, this);
	}

	~Jovian6Plugin() override
	{
		quit_.store(true);
		if (worker_.joinable())
			worker_.join();
	}

	// ---- presets ------------------------------------------------------------------------------------------------------------
	void parameterChanged(int index, float plain) override
	{
		if (index < 0 || index >= kNumParams || t_pushing == index)
			return;
		if (isSynth(index)) {
			if (index == kBendLever) { // released: the MPC resets it to its minimum (value -1) in one step from wherever it was
				const float prev = bendPrev_.exchange(plain);
				if (plain <= -0.999f && prev > -0.95f)
					snapBend_.store(true);
			}
			if (!loading_.load())
				buttonRules(index, plain >= 0.5f);
			return;
		}
		localChanged(index, plain);
	}

	bool formatValue(int index, float plain, std::string &out) override
	{
		(void)plain;
		if (index == kFavName) {
			std::lock_guard<std::mutex> g(favMu_);
			out = kbName_ + "_";
			return true;
		}
		if (!isSynth(index) && index != kKbOpen) {
			out = "";
			return true;
		}
		return false;
	}

	void saveExtraState(std::vector<uint8_t> &out) override
	{
		char b[48];
		std::snprintf(b, sizeof b, "JOV6 prog=%d", currentProgram_);
		out.assign(b, b + std::strlen(b));
	}

	void loadExtraState(const uint8_t *data, size_t size) override
	{
		const std::string s(reinterpret_cast<const char *>(data), size);
		const size_t at = s.find("prog=");
		if (s.compare(0, 5, "JOV6 ") == 0 && at != std::string::npos) {
			const int prog = std::atoi(s.c_str() + at + 5);
			if (prog >= 0 && prog < kNumFactory + kFavSlots)
				currentProgram_ = prog;
		}
	}

	// effSetChunk (wrapped below): the program re-pick that follows a project load is ignored.
	VstIntPtr setChunk(AEffect *e, VstIntPtr value, void *ptr, VstIntPtr (*orig)(AEffect *, VstInt32, VstInt32, VstIntPtr, void *, float))
	{
		loading_.store(true);   // a state load sets every parameter in turn: the button rules stay out of it
		const VstIntPtr r = orig(e, effSetChunk, 0, value, ptr, 0.0f);
		loading_.store(false);
		if (r) {
			ignoreProgUntil_.store(nowMs() + 2000);
			stateAt_.store(nowMs());
			wantDisplay_.store(true);
		}
		return r;
	}

	// The MPC picked a program in its PRESET menu. prev = the program before the pick (the framework has stored the new one).
	void programPicked(int prev, int prog)
	{
		if (prog < 0 || prog >= kNumFactory + kFavSlots)
			return;
		if (nowMs() < ignoreProgUntil_.load() || prog == prev) {
			currentProgram_ = prev;
			return;
		}
		std::vector<float> vals;
		if (prog == 0)
			vals = defaults_;
		else if (prog < kNumFactory)
			vals = factory_[size_t(prog - 1)];
		else {
			std::lock_guard<std::mutex> g(favMu_);
			const Fav &f = favs_[size_t(prog - kNumFactory)];
			if (!f.used)
				return; // an empty slot: nothing changes, but it is the picked one
			vals = f.values;
		}
		applyValues(vals);
	}

	void prepare(double sampleRate, int maxBlockSize) override
	{
		// Both qualities prepared here (they allocate nothing later), so QUALITY switches without allocating on the
		// audio thread; only the one in use renders.
		rate_ = sampleRate;
		maxBlock_ = maxBlockSize > 0 ? maxBlockSize : 512;
		for (int q = 0; q < 2; ++q) {
			engines_[q].eco = q == 1;
			engines_[q].patch = patch();
			engines_[q].prepare(sampleRate, maxBlock_);
		}
		mono_.assign(size_t(maxBlock_), 0.0f);
		current_ = wantEco() ? 1 : 0;
	}

	void reset() override
	{
		for (auto &e : engines_)
			e.allNotesOff();
	}

	void process(mpc::ProcessContext &ctx) override
	{
		[[maybe_unused]] DenormalGuard guard; // does nothing off aarch64
		const int n = ctx.numFrames;
		if (n > int(mono_.size()))
			return; // the host promised maxBlockSize; never allocate here
		const int want = wantEco() ? 1 : 0;
		if (want != current_) {
			engines_[current_].allNotesOff();
			current_ = want;
		}
		jp6::Engine &e = engines_[current_];
		e.patch = patch();
		const mpc::Transport &t = ctx.transport;
		e.setTransport(t.tempoValid ? t.bpm : 0.0, t.playing, t.ppqValid ? t.ppqPos : 0.0);
		int nev = 0;
		for (int i = 0; i < ctx.numMidiEvents && nev < kMaxEvents; ++i) {
			const mpc::MidiEvent &m = ctx.midi[i];
			if (m.size < 2 || m.status() < 0x80 || m.status() == 0xF0)
				continue;
			jp6::Event &ev = events_[nev++];
			ev.frame = std::min(std::max(m.sampleOffset, 0), n - 1);
			ev.b[0] = m.data[0];
			ev.b[1] = m.data[1];
			ev.b[2] = m.size > 2 ? m.data[2] : 0;
		}
		e.render(mono_.data(), n, events_, nev);
		for (int c = 0; c < ctx.numOutputs; ++c)
			std::memcpy(ctx.outputs[c], mono_.data(), sizeof(float) * size_t(n));
	}

	// VCO-1: 32' .. 2' in semitones (49); VCO-2: LOW, the same 49, HIGH.
	static std::vector<std::string> rangeNames(bool vco2)
	{
		static const char *kFeet[] = {"32'", "16'", "8'", "4'", "2'"};
		std::vector<std::string> v;
		if (vco2)
			v.push_back("Low");
		for (int i = 0; i <= 48; ++i) {
			char b[16];
			if (i % 12 == 0)
				std::snprintf(b, sizeof b, "%s", kFeet[i / 12]);
			else
				std::snprintf(b, sizeof b, "%s +%d", kFeet[i / 12], i % 12);
			v.push_back(b);
		}
		if (vco2)
			v.push_back("High");
		return v;
	}

private:
	static mpc::PluginInfo makeInfo()
	{
		mpc::PluginInfo info;
		info.name = JOV6_NAME;
		info.vendor = "sd88me";
		static constexpr char uid[4] = {JOV6_UID};
		info.uniqueId = MPC_FOURCC(uid[0], uid[1], uid[2], uid[3]);
		info.version = 100; // 1.0.0 (plugin.json's version)
		info.isInstrument = true;
		info.numInputs = 0;
		info.numOutputs = 2;
		info.tailSamples = 0;
		return info;
	}

	bool wantEco()
	{
		const int q = getInt(kQuality);
		return q == kEco || (q == kAuto && kGen1);
	}

	jp6::Patch patch()
	{
		auto s = [this](int i) { return get(i) / 10.0f; };
		auto on = [this](int i) { return getInt(i) != 0; };
		jp6::Patch p;
		p.lfoRate = s(kLfoRate);
		p.lfoDelay = s(kLfoDelay);
		p.lfoWave = getInt(kLfoWave);
		p.vcoModLfo = s(kVcoModLfo);
		p.vcoModEnv = s(kVcoModEnv);
		p.vcoModTo1 = on(kVcoModTo1);
		p.vcoModTo2 = on(kVcoModTo2);
		p.pw = s(kPw);
		p.pwm = s(kPwm);
		p.pwmSrc = getInt(kPwmSrc);
		p.xmodManual = s(kXmodManual);
		p.xmodEnv = s(kXmodEnv);
		p.vco1Range = getInt(kVco1Range) - 24;
		p.v1Tri = on(kV1Tri);
		p.v1Saw = on(kV1Saw);
		p.v1Pulse = on(kV1Pulse);
		p.v1Square = on(kV1Square);
		p.sync = on(kSync12) ? jp6::kSync1to2 : on(kSync21) ? jp6::kSync2to1 : jp6::kSyncOff;
		p.vco2Range = getInt(kVco2Range);
		p.vco2Tune = get(kVco2Tune);
		p.v2Tri = on(kV2Tri);
		p.v2Saw = on(kV2Saw);
		p.v2Pulse = on(kV2Pulse);
		p.v2Noise = on(kV2Noise);
		p.mix = s(kMix);
		p.vcfMode = on(kVcfHpf) && on(kVcfLpf) ? 1 : on(kVcfHpf) ? 2 : 0;
		p.vcfFreq = s(kVcfFreq);
		p.vcfRes = s(kVcfRes);
		p.vcfEnvSrc = getInt(kVcfEnvSrc);
		p.vcfEnv = s(kVcfEnv);
		p.vcfLfo = s(kVcfLfo);
		p.vcfKybd = s(kVcfKybd);
		p.vcaLevel = s(kVcaLevel);
		p.vcaLfo = s(kVcaLfo);
		p.env1Invert = getInt(kEnv1Pol) != 0;
		p.e1a = s(kE1A);
		p.e1d = s(kE1D);
		p.e1s = s(kE1S);
		p.e1r = s(kE1R);
		p.e1kf = s(kE1Kf);
		p.e2a = s(kE2A);
		p.e2d = s(kE2D);
		p.e2s = s(kE2S);
		p.e2r = s(kE2R);
		p.e2kf = s(kE2Kf);
		p.glideTime = s(kGlideTime);
		p.glide = on(kGlideGliss) ? jp6::kGlissando : on(kGlidePorta) ? jp6::kPortamento : jp6::kGlideOff;
		const bool up = on(kArpUp), down = on(kArpDown);
		p.arpMode = up && down ? (downFirst_.load() ? jp6::kArpDownUp : jp6::kArpUpDown) : up ? jp6::kArpUp : down ? jp6::kArpDown : jp6::kArpOff;
		p.arpRange = getInt(kArpRange) + 1;
		p.arpRate = s(kArpRate);
		p.arpSync = getInt(kArpSync);
		p.assign = on(kPoly2) ? jp6::kPoly2 : on(kPoly1) ? jp6::kPoly1 : on(kSolo) && on(kUnison) ? jp6::kSoloUnison : on(kSolo) ? jp6::kSolo : on(kUnison) ? jp6::kUnison : jp6::kPoly1;
		p.detune = s(kDetune);
		p.hold = on(kHold);
		p.bendVco = s(kBendVco);
		p.bendVcf = s(kBendVcf);
		p.bendTo1 = on(kBendTo1);
		p.bendTo2 = on(kBendTo2);
		p.bendWide = on(kBendWide);
		p.lfo2Vco = s(kLfo2Vco);
		p.lfo2Vcf = s(kLfo2Vcf);
		p.lfo2Rate = s(kLfo2Rate);
		p.lfo2Rise = s(kLfo2Rise);
		p.lfo2Trig = get(kLfo2Trig) > 0.001f;
		p.bendLever = get(kBendLever);
		p.volume = s(kVolume);
		p.masterTune = get(kMasterTune);
		return p;
	}

	// ---- the panel's button rules ------------------------------------------------------------------------------------------
	// Groups of toggles that behave as the original's buttons do (owner's manual p.9-12, p.17-18). A rule's corrections are stored
	// at once (process() reads them) and told to the host by the worker.
	void setLinked(int i, bool v)
	{
		if ((get(i) >= 0.5f) == v)
			return;
		values_[size_t(i)]->store(v ? 1.0f : 0.0f, std::memory_order_relaxed);
		tell_[size_t(i)].store(true);
	}
	void buttonRules(int i, bool lit)
	{
		auto any = [this](std::initializer_list<int> l) { for (int k : l) if (get(k) >= 0.5f) return true; return false; };
		switch (i) {
		case kSync12: if (lit) setLinked(kSync21, false); break;
		case kSync21: if (lit) setLinked(kSync12, false); break;
		case kGlidePorta: if (lit) setLinked(kGlideGliss, false); break;
		case kGlideGliss: if (lit) setLinked(kGlidePorta, false); break;
		case kVcfHpf: if (!lit && !any({kVcfLpf})) setLinked(kVcfHpf, true); break;   // one of the two stays lit
		case kVcfLpf: if (!lit && !any({kVcfHpf})) setLinked(kVcfLpf, true); break;
		case kArpUp: if (lit) downFirst_.store(get(kArpDown) >= 0.5f); break;          // DOWN held first, then UP: down & up
		case kArpDown: if (lit) downFirst_.store(false); break;
		case kPoly1: case kPoly2:
			if (lit) {
				setLinked(i == kPoly1 ? kPoly2 : kPoly1, false);
				setLinked(kSolo, false);
				setLinked(kUnison, false);
			} else if (!any({kSolo, kUnison, kPoly1, kPoly2}))
				setLinked(i, true);
			break;
		case kSolo: case kUnison:
			if (lit) {
				setLinked(kPoly1, false);
				setLinked(kPoly2, false);
			} else if (!any({kSolo, kUnison, kPoly1, kPoly2}))
				setLinked(i, true);
			break;
		default: break;
		}
	}

	// ---- presets (private) ----------------------------------------------------------------------------------------------------
	struct Fav {
		bool used = false;
		std::string name;
		std::vector<float> values; // kNumParams plain values (only the sound's are used)
		std::string path;          // the user preset file (.xpl) it came from
	};

	static bool inPreset(int i) { return isSynth(i) && i != kQuality && i != kVolume && i != kMasterTune && i != kBendLever && i != kLfo2Trig; }

	// Set the sound's values without calling parameterChanged; process() reads them, the worker tells the host.
	void applyValues(const std::vector<float> &v)
	{
		for (int i = 0; i < kNumParams && i < int(v.size()); ++i)
			if (inPreset(i))
				values_[size_t(i)]->store(param(i).toNormalised(v[size_t(i)]), std::memory_order_relaxed);
		tellAll_.store(true);
	}

	void pushValue(int i, float plain)
	{
		values_[size_t(i)]->store(param(i).toNormalised(plain), std::memory_order_relaxed);
		t_pushing = i;
		notifyHostParameterChanged(i);
		t_pushing = -1;
	}

	void workerMain()
	{
		while (!quit_.load()) {
			std::this_thread::sleep_for(std::chrono::milliseconds(10));
			tickOnce();
		}
	}

	void tickOnce()
	{
		const long long now = nowMs();
		for (int i = 0; i < kFavAdd; ++i)   // the button rules' corrections
			if (tell_[size_t(i)].exchange(false)) {
				t_pushing = i;
				notifyHostParameterChanged(i);
				t_pushing = -1;
			}
		for (int i = kFavAdd; i < kNumParams; ++i)
			if (release_[i].exchange(false)) {
				held_[i].store(false);
				pushValue(i, 0.0f);
			}
		if (tellAll_.exchange(false)) { // a program pick: every setting moved
			for (int i = 0; i < kNumParams; ++i) {
				if (!isSynth(i))
					continue;
				t_pushing = i;
				notifyHostParameterChanged(i);
				t_pushing = -1;
			}
			wantDisplay_.store(true);
		}
		// a project saved with the keyboard open: it comes back closed
		if (!kbOpen_.load() && get(kKbOpen) >= 0.5f && now - stateAt_.load() > 500)
			kbDirty_.store(true);
		if (favDirty_.exchange(false)) { // new names in the PRESET menu
			writeQueuedXpl();
			scanUser(true);
			lastScan_ = now;
			wantDisplay_.store(true);
		}
		if (now - lastScan_ >= 3000) { // a preset saved with the MPC's own save icon
			lastScan_ = now;
			if (scanUser(false))
				wantDisplay_.store(true);
		}
		if (snapBend_.exchange(false)) { // the bender was let go: the MPC puts it back at its minimum; the lever springs to the middle
			pushValue(kBendLever, 0.0f);
			bendPrev_.store(0.0f);
		}
		// the keyboard opened or closed, or the typed name changed. Held for half a second after a state load: the host reads
		// the restored values back then (host_sim's round trip), and a name redraw then would look like a lost value.
		if (now - stateAt_.load() > 500 && kbDirty_.exchange(false)) {
			pushValue(kKbOpen, kbOpen_.load() ? 1.0f : 0.0f);
			counter_ = (counter_ + 1) % 1024;
			pushValue(kFavName, float(counter_));
			wantDisplay_.store(true);
		}
		// at most every 100 ms, never periodically: it re-lists the programs and closes the PRESET menu
		if (wantDisplay_.load() && now - lastDisplay_ >= 100) {
			wantDisplay_.store(false);
			lastDisplay_ = now;
			requestDisplayUpdate();
		}
	}

	// The PRESET picker's U01 .. U32 are the user's preset files: <drive>/MPC Documents/Plugin Presets/Instruments/<plugin folder>/*.xpl.
	// The MPC's own save icon and this plugin's SAVE both write there. Sorted by name; read here, rescanned when the folder changes.
	static std::string readAll(const std::string &path)
	{
		std::string out;
		if (FILE *f = std::fopen(path.c_str(), "rb")) {
			char b[4096];
			size_t n;
			while ((n = std::fread(b, 1, sizeof b, f)) > 0 && out.size() < (1u << 20))
				out.append(b, n);
			std::fclose(f);
		}
		return out;
	}

	static std::vector<uint8_t> decodeBase64(const std::string &t)
	{
		std::vector<uint8_t> o;
		uint32_t acc = 0;
		int bits = 0;
		for (char c : t) {
			int v;
			if (c >= 'A' && c <= 'Z') v = c - 'A';
			else if (c >= 'a' && c <= 'z') v = c - 'a' + 26;
			else if (c >= '0' && c <= '9') v = c - '0' + 52;
			else if (c == '+') v = 62;
			else if (c == '/') v = 63;
			else continue;
			acc = (acc << 6) | uint32_t(v);
			bits += 6;
			if (bits >= 8) {
				bits -= 8;
				o.push_back(uint8_t(acc >> bits));
				acc &= (1u << bits) - 1;
			}
		}
		return o;
	}

	// JUCE's own base 64 (what the MPC writes in <state>): "<size>.<data>", six bits at a time, low bits first.
	static std::vector<uint8_t> decodeJuceBase64(const std::string &t)
	{
		static const char *chars = ".ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+";
		const size_t dot = t.find('.');
		if (dot == std::string::npos)
			return {};
		const size_t size = size_t(std::atoi(t.c_str()));
		if (size == 0 || size > (1u << 20))
			return {};
		std::vector<uint8_t> o(size, 0);
		size_t k = 0;
		for (size_t i = dot + 1; i < t.size(); ++i, ++k) {
			const char *c = std::strchr(chars, t[i]);
			if (!c || !*c)
				continue;
			const int v = int(c - chars);
			for (int b = 0; b < 6; ++b) {
				const size_t pos = k * 6 + size_t(b);
				if ((pos >> 3) < size && ((v >> b) & 1))
					o[pos >> 3] |= uint8_t(1u << (pos & 7));
			}
		}
		return o;
	}

	static std::string between(const std::string &t, const char *open, const char *close)
	{
		const size_t a = t.find(open);
		if (a == std::string::npos)
			return "";
		const size_t b = t.find(close, a + std::strlen(open));
		return b == std::string::npos ? "" : t.substr(a + std::strlen(open), b - a - std::strlen(open));
	}

	bool parseXpl(const std::string &path, std::vector<float> &vals)
	{
		const std::string text = readAll(path);
		std::vector<uint8_t> bank;
		const std::string s64 = between(text, "<state64>", "</state64>"), sj = between(text, "<state>", "</state>");
		if (!s64.empty())
			bank = decodeBase64(s64);
		else if (!sj.empty())
			bank = decodeJuceBase64(sj);
		if (bank.size() < 160 + 12 || std::memcmp(bank.data(), "CcnK", 4) != 0 || std::memcmp(bank.data() + 8, "FBCh", 4) != 0)
			return false;
		const uint8_t *c = bank.data() + 160;
		const size_t n = bank.size() - 160;
		if (n < 12 || std::memcmp(c, "MPCP", 4) != 0)
			return false;
		auto u32 = [&](size_t at) { return uint32_t(c[at]) | uint32_t(c[at + 1]) << 8 | uint32_t(c[at + 2]) << 16 | uint32_t(c[at + 3]) << 24; };
		const uint32_t version = u32(4), count = u32(8);
		size_t pos = 12;
		vals = defaults_;
		for (uint32_t k = 0; k < count; ++k) {
			if (pos + 1 > n)
				return false;
			const size_t idLen = c[pos++];
			const size_t step = 4 + (version >= 2 ? 4 : 0);
			if (pos + idLen + step > n)
				return false;
			const std::string id(reinterpret_cast<const char *>(c + pos), idLen);
			pos += idLen;
			float plain;
			const uint32_t raw = u32(pos);
			std::memcpy(&plain, &raw, 4);
			pos += step;
			for (int i = 0; i < kNumParams; ++i)
				if (inPreset(i) && id == param(i).id)
					vals[size_t(i)] = std::min(std::max(plain, param(i).min), param(i).max);
		}
		return true;
	}

	// The MPC's PRESET picker lists the plugin's own Presets/ folder, not the user-preset folder: each user preset is copied there as
	// "100-User-<name>.xpl" (a folder "User" in the picker), and a copy whose preset is gone is removed.
	void mirrorUser(const std::string &dir, const std::vector<std::string> &files)
	{
		const std::string pdir = mpc::detail::computePluginFolder() + "/Presets";
		struct stat st0;
		if (dir.empty() || ::stat(pdir.c_str(), &st0) != 0)
			return;
		auto mirrorName = [](const std::string &n) {
			std::string m = n.substr(0, n.size() - 4);
			for (char &c : m)
				if (c == '-')
					c = ' ';
			return "100-User-" + m + ".xpl";
		};
		std::vector<std::string> want;
		for (const std::string &n : files) {
			const std::string m = mirrorName(n);
			want.push_back(m);
			const std::string src = readAll(dir + "/" + n), dst = pdir + "/" + m;
			if (src.empty() || readAll(dst) == src)
				continue;
			if (FILE *f = std::fopen((dst + ".tmp").c_str(), "wb")) {
				const bool ok = std::fwrite(src.data(), 1, src.size(), f) == src.size();
				if (std::fclose(f) == 0 && ok)
					std::rename((dst + ".tmp").c_str(), dst.c_str());
				else
					std::remove((dst + ".tmp").c_str());
			}
		}
		if (DIR *d = ::opendir(pdir.c_str())) {
			std::vector<std::string> stale;
			while (dirent *e = ::readdir(d)) {
				const std::string n = e->d_name;
				if (n.compare(0, 9, "100-User-") == 0 && n.size() > 13 && n.compare(n.size() - 4, 4, ".xpl") == 0 &&
				    std::find(want.begin(), want.end(), n) == want.end())
					stale.push_back(n);
			}
			::closedir(d);
			for (const std::string &n : stale)
				std::remove((pdir + "/" + n).c_str());
		}
	}

	bool scanUser(bool force) // true when the list of user presets changed
	{
		const std::string dir = userPresetDir();
		std::vector<std::string> files;
		if (!dir.empty())
			if (DIR *d = ::opendir(dir.c_str())) {
				while (dirent *e = ::readdir(d)) {
					const std::string n = e->d_name;
					if (n.size() > 4 && ::strcasecmp(n.c_str() + n.size() - 4, ".xpl") == 0)
						files.push_back(n);
				}
				::closedir(d);
			}
		std::sort(files.begin(), files.end(), [](const std::string &a, const std::string &b) { return ::strcasecmp(a.c_str(), b.c_str()) < 0; });
		mirrorUser(dir, files);
		std::string sig;
		for (const std::string &n : files) {
			struct stat st;
			if (::stat((dir + "/" + n).c_str(), &st) == 0)
				sig += n + ":" + std::to_string((long long)st.st_size) + ":" + std::to_string((long long)st.st_mtime) + "|";
		}
		if (!force && sig == userSig_)
			return false;
		userSig_ = sig;
		std::vector<Fav> next(kFavSlots);
		int slot = 0;
		for (const std::string &n : files) {
			if (slot >= kFavSlots)
				break;
			Fav v;
			v.path = dir + "/" + n;
			if (!parseXpl(v.path, v.values))
				continue;
			v.name = n.substr(0, n.size() - 4);
			if (v.name.size() > size_t(kFavNameMax))
				v.name.resize(size_t(kFavNameMax));
			v.used = true;
			next[size_t(slot++)] = v;
		}
		std::lock_guard<std::mutex> g(favMu_);
		favs_ = next;
		for (int i = 0; i < kFavSlots; ++i)
			nameProgram(i);
		return true;
	}

	// The SDK's installers write the library's path into each Presets/*.xpl; a folder copied by hand still has the placeholder
	// "@LIBRARY@", and the MPC loads a preset only when that path is the library's own. So the plugin fixes its files at load
	// (the picker shows them from the next load on).
	void retargetPresets()
	{
		const std::string folder = mpc::detail::computePluginFolder(), lib = mpc::detail::libraryPath();
		if (folder.empty() || lib.empty())
			return;
		DIR *d = ::opendir((folder + "/Presets").c_str());
		if (!d)
			return;
		std::vector<std::string> files;
		while (dirent *e = ::readdir(d)) {
			const std::string n = e->d_name;
			if (n.size() > 4 && ::strcasecmp(n.c_str() + n.size() - 4, ".xpl") == 0)
				files.push_back(folder + "/Presets/" + n);
		}
		::closedir(d);
		const std::string marker = "@LIBRARY@", path = xmlText(lib);
		for (const std::string &f : files) {
			std::string t = readAll(f);
			size_t at = t.find(marker);
			if (at == std::string::npos)
				continue;
			for (; at != std::string::npos; at = t.find(marker, at + path.size()))
				t.replace(at, marker.size(), path);
			if (FILE *o = std::fopen((f + ".tmp").c_str(), "wb")) {
				const bool ok = std::fwrite(t.data(), 1, t.size(), o) == t.size();
				if (std::fclose(o) == 0 && ok)
					std::rename((f + ".tmp").c_str(), f.c_str());
				else
					std::remove((f + ".tmp").c_str());
			}
		}
	}

	void loadFavs()
	{
		retargetPresets();
		{
			std::lock_guard<std::mutex> g(favMu_);
			favs_.assign(kFavSlots, Fav());
		}
		scanUser(true);
	}

	// ---- the MPC's preset browser: SAVE also writes <drive>/MPC Documents/Plugin Presets/Instruments/<plugin folder>/<name>.xpl,
	// the MPC's own user-preset file (a plugin state in a VST bank, base 64; the MPC matches it on the library path and uid).
	static std::string b64(const std::vector<uint8_t> &d)
	{
		static const char *t = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
		std::string o;
		for (size_t i = 0; i < d.size(); i += 3) {
			const uint32_t v = (uint32_t(d[i]) << 16) | (i + 1 < d.size() ? uint32_t(d[i + 1]) << 8 : 0) | (i + 2 < d.size() ? d[i + 2] : 0);
			o += t[(v >> 18) & 63];
			o += t[(v >> 12) & 63];
			o += i + 1 < d.size() ? t[(v >> 6) & 63] : '=';
			o += i + 2 < d.size() ? t[v & 63] : '=';
		}
		return o;
	}

	static std::string xmlText(const std::string &s)
	{
		std::string o;
		for (char c : s)
			switch (c) {
			case '&': o += "&amp;"; break;
			case '<': o += "&lt;"; break;
			case '>': o += "&gt;"; break;
			case '"': o += "&quot;"; break;
			default: o += c;
			}
		return o;
	}

	std::string userPresetDir() // "" when the plugin folder is not where the MPC keeps its drives
	{
		const std::string folder = mpc::detail::computePluginFolder(); // <drive>/VST2 Plugins/<Manufacturer - VST - Name>
		const size_t a = folder.rfind('/');
		if (a == std::string::npos || a == 0)
			return "";
		const size_t b = folder.rfind('/', a - 1);
		if (b == std::string::npos || b == 0)
			return "";
		return folder.substr(0, b) + "/MPC Documents/Plugin Presets/Instruments/" + folder.substr(a + 1);
	}

	static void makeDirs(const std::string &path)
	{
		for (size_t i = 1; i <= path.size(); ++i)
			if (i == path.size() || path[i] == '/')
				::mkdir(path.substr(0, i).c_str(), 0755);
	}

	void writeXpl(const std::string &rawName, const std::vector<float> &vals)
	{
		const std::string dir = userPresetDir();
		if (dir.empty())
			return;
		std::string name;
		for (char c : rawName)
			name += (std::strchr("/\\:*?\"<>|-", c) ? ' ' : c);
		if (name.empty())
			name = "User";
		// the framework's state chunk: "MPCP" | u32 version 2 | u32 n | { u8 idLen, id, f32 plain, f32 normalised }* | u32 extraLen | extra
		std::vector<uint8_t> chunk, extra;
		auto putU32 = [&chunk](uint32_t v) { for (int i = 0; i < 4; ++i) chunk.push_back(uint8_t(v >> (8 * i))); };
		auto putF32 = [&putU32](float f) { uint32_t v; std::memcpy(&v, &f, 4); putU32(v); };
		chunk.insert(chunk.end(), {'M', 'P', 'C', 'P'});
		putU32(2);
		putU32(uint32_t(kNumParams));
		for (int i = 0; i < kNumParams; ++i) {
			const float x = isSynth(i) ? vals[size_t(i)] : defaults_[size_t(i)];
			const std::string &id = param(i).id;
			chunk.push_back(uint8_t(id.size()));
			chunk.insert(chunk.end(), id.begin(), id.end());
			putF32(x);
			putF32(param(i).toNormalised(x));
		}
		saveExtraState(extra);
		putU32(uint32_t(extra.size()));
		chunk.insert(chunk.end(), extra.begin(), extra.end());
		// the VST bank ('FBCh', big-endian) round it: 160 bytes of header
		std::vector<uint8_t> bank;
		auto be32 = [&bank](uint32_t v) { for (int i = 3; i >= 0; --i) bank.push_back(uint8_t(v >> (8 * i))); };
		bank.insert(bank.end(), {'C', 'c', 'n', 'K'});
		be32(uint32_t(160 + chunk.size() - 8));
		bank.insert(bank.end(), {'F', 'B', 'C', 'h'});
		be32(1);
		be32(info().uniqueId);
		be32(uint32_t(info().version));
		be32(uint32_t(programs_.size()));
		bank.resize(156, 0);
		be32(uint32_t(chunk.size()));
		bank.insert(bank.end(), chunk.begin(), chunk.end());
		const int v = info().version;
		char ver[32], uid[16], when[32];
		std::snprintf(ver, sizeof ver, "%d.%d.%d.%d", v / 1000, v / 100 % 10, v / 10 % 10, v % 10);
		std::snprintf(uid, sizeof uid, "%08x", unsigned(info().uniqueId));
		const std::time_t t = std::time(nullptr);
		std::strftime(when, sizeof when, "%Y-%m-%d-%H-%M", std::localtime(&t));
		makeDirs(dir);
		const std::string path = dir + "/" + name + ".xpl", tmp = path + ".tmp";
		FILE *f = std::fopen(tmp.c_str(), "w");
		if (!f)
			return;
		const bool ok = std::fprintf(f,
			"<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n\n<pluginstate>\n  <version file=\"1\" date=\"%s\"/>\n"
			"  <PLUGIN name=\"%s\" format=\"VST\" category=\"Synth\" manufacturer=\"%s\"\n          version=\"%s\" file=\"%s\"\n"
			"          uid=\"%s\" isInstrument=\"1\" fileTime=\"0\" infoUpdateTime=\"0\"\n          numInputs=\"0\" numOutputs=\"2\" isShell=\"0\"/>\n"
			"  <preset>%s</preset>\n  <state64>%s</state64>\n</pluginstate>\n",
			when, xmlText(info().name).c_str(), xmlText(info().vendor).c_str(), ver, xmlText(mpc::detail::libraryPath()).c_str(), uid,
			xmlText(name).c_str(), b64(bank).c_str()) > 0;
		const bool closed = std::fclose(f) == 0;
		if (ok && closed) {
			std::rename(tmp.c_str(), path.c_str());
			lastSaved_ = path;
		} else
			std::remove(tmp.c_str());
	}

	void writeQueuedXpl() // worker thread
	{
		std::vector<std::pair<std::string, std::vector<float>>> q;
		{
			std::lock_guard<std::mutex> g(favMu_);
			q.swap(xplQueue_);
		}
		std::vector<std::string> del;
		{
			std::lock_guard<std::mutex> g(favMu_);
			del.swap(xplDelete_);
			if (xplDeleteLast_)
				del.push_back(lastSaved_);
			xplDeleteLast_ = false;
		}
		if (!del.empty() && !lastSaved_.empty() && std::find(del.begin(), del.end(), lastSaved_) != del.end())
			lastSaved_.clear();
		for (auto &e : q)
			writeXpl(e.first, e.second);
		for (auto &f : del)
			std::remove(f.c_str());
	}

	// "id=value ..." (plain values) into v; unknown ids are skipped. Modifies text.
	void parseValues(char *text, std::vector<float> &v)
	{
		char *save = nullptr;
		for (char *tok = strtok_r(text, " ", &save); tok; tok = strtok_r(nullptr, " ", &save)) {
			char *eq = std::strchr(tok, '=');
			if (!eq)
				continue;
			*eq = 0;
			for (int i = 0; i < kNumParams; ++i)
				if (isSynth(i) && !std::strcmp(tok, param(i).id.c_str())) {
					const float x = float(std::atof(eq + 1));
					v[size_t(i)] = std::min(std::max(x, param(i).min), param(i).max);
				}
		}
	}

	void nameProgram(int i) // favMu_ held
	{
		char b[8];
		std::snprintf(b, sizeof b, "U%02d ", i + 1);
		programs_[size_t(kNumFactory + i)].name = b + (favs_[size_t(i)].used ? favs_[size_t(i)].name : std::string("--"));
	}

	std::string currentName() // the picked preset's name, without the "U01 " prefix
	{
		const int p = currentProgram_;
		if (p == 0)
			return "Init";
		if (p > 0 && p < kNumFactory)
			return jp6::kFactoryPresets[p - 1].name;
		std::lock_guard<std::mutex> g(favMu_);
		if (p >= kNumFactory && p < kNumFactory + kFavSlots && favs_[size_t(p - kNumFactory)].used)
			return favs_[size_t(p - kNumFactory)].name;
		return "";
	}

	void closeKeyboard()
	{
		if (kbOpen_.exchange(false))
			kbDirty_.store(true);
	}

	void typeKey(int k) // favMu_ held; k = 0 .. kKbCount - 1
	{
		const int nchars = int(sizeof kKbChars - 1);
		if (k <= nchars) { // a character or space
			if (int(kbName_.size()) >= kFavNameMax)
				return;
			char c = k < nchars ? kKbChars[k] : ' ';
			const bool cap = kbName_.empty() || kbName_.back() == ' ';
			if (c >= 'A' && c <= 'Z') {
				if (cap == kbShift_)
					c = char(c - 'A' + 'a'); // capital at the start and after a space; SHIFT flips the next letter
				kbShift_ = false;
			}
			kbName_ += c;
		} else if (k == nchars + 1) {
			if (!kbName_.empty())
				kbName_.pop_back();
		} else if (k == nchars + 2)
			kbShift_ = !kbShift_;
	}

	void localChanged(int index, float plain)
	{
		if (index == kFavName || index == kKbOpen)
			return; // set by the plugin only
		if (plain < 0.5f) {
			held_[index].store(false);
			return;
		}
		if (held_[index].exchange(true))
			return;
		release_[index].store(true); // a momentary: back to 0 on the next worker pass
		const long long now = nowMs();
		if (now - lastFire_[index] < 250)
			return; // the second report of one tap
		lastFire_[index] = now;
		if (index == kArpRangeStep) { // ARPEGGIO RANGE: 1 -> 2 -> 3 -> 4 -> 1
			const int r = (getInt(kArpRange) + 1) % 4;
			values_[size_t(kArpRange)]->store(param(kArpRange).toNormalised(float(r)), std::memory_order_relaxed);
			tell_[size_t(kArpRange)].store(true);
			return;
		}
		if (index >= kKbFirst) {
			if (!kbOpen_.load())
				return;
			const int k = index - kKbFirst, nchars = int(sizeof kKbChars - 1);
			if (k == nchars + 3) { // CANCEL
				closeKeyboard();
				return;
			}
			if (k == nchars + 4) { // SAVE
				saveTyped();
				return;
			}
			{
				std::lock_guard<std::mutex> g(favMu_);
				typeKey(k);
			}
			kbDirty_.store(true);
			return;
		}
		if (index == kFavAdd) { // open the keyboard on the preset's name; the sound is taken now
			std::vector<float> vals;
			for (int i = 0; i < kNumParams; ++i)
				vals.push_back(get(i));
			std::string name = currentName();
			if (name.size() > size_t(kFavNameMax))
				name.resize(size_t(kFavNameMax));
			{
				std::lock_guard<std::mutex> g(favMu_);
				kbValues_ = vals;
				kbName_ = name;
				kbShift_ = false;
			}
			kbOpen_.store(true);
			kbDirty_.store(true);
			return;
		}
		if (index == kFavDel) { // the preset this plugin saved last (the MPC's own browser handles the others)
			std::lock_guard<std::mutex> g(favMu_);
			xplDeleteLast_ = true;
			favDirty_.store(true);
		}
	}

	void saveTyped()
	{
		std::string name;
		std::vector<float> vals;
		{
			std::lock_guard<std::mutex> g(favMu_);
			vals = kbValues_;
			name = kbName_;
		}
		while (!name.empty() && name.back() == ' ')
			name.pop_back();
		if (name.empty())
			name = "User";
		closeKeyboard();
		{
			std::lock_guard<std::mutex> g(favMu_);
			xplQueue_.push_back({name, vals}); // the worker writes the file, then the PRESET picker re-reads the folder
		}
		favDirty_.store(true);
	}

	std::vector<float> defaults_; // the parameters' defaults: Init
	std::vector<std::vector<float>> factory_; // the factory presets, over Init
	std::string favFile_;
	std::mutex favMu_;
	std::vector<Fav> favs_;
	std::atomic<bool> favDirty_{false}, tellAll_{false}, wantDisplay_{false};
	std::vector<std::pair<std::string, std::vector<float>>> xplQueue_; // favMu_: presets to write as MPC preset files
	std::vector<std::string> xplDelete_; // favMu_: files to delete
	bool xplDeleteLast_ = false;   // favMu_: DELETE was pressed
	std::string userSig_; // worker thread: the user preset folder as last read
	long long lastScan_ = 0;
	std::atomic<float> bendPrev_{0.0f};
	std::atomic<bool> snapBend_{false};
	std::string lastSaved_; // worker thread: the user preset file this plugin saved last (DELETE removes it)
	std::atomic<bool> kbOpen_{false}, kbDirty_{false};
	std::string kbName_;          // favMu_: the name being typed
	std::vector<float> kbValues_; // favMu_: the sound SAVE PRESET took
	bool kbShift_ = false;
	std::atomic<bool> held_[kNumParams] = {};
	std::atomic<bool> tell_[kNumParams] = {};
	std::atomic<bool> downFirst_{false}, loading_{false};
	std::atomic<bool> release_[kNumParams] = {};
	long long lastFire_[kNumParams] = {0};
	std::thread worker_;
	std::atomic<bool> quit_{false};
	std::atomic<long long> ignoreProgUntil_{0}, stateAt_{0};
	int counter_ = 0;
	long long lastDisplay_ = 0;

	jp6::Engine engines_[2]; // HQ, ECO
	int current_ = 0;
	double rate_ = 44100;
	int maxBlock_ = 512;
	std::vector<float> mono_;
	jp6::Event events_[kMaxEvents];
};

// The same entry as MPC_PLUGIN_ENTRY, plus a wrapped effSetChunk and effSetProgram (presets, the re-pick rule).
namespace {
VstIntPtr (*g_origDispatcher)(AEffect *, VstInt32, VstInt32, VstIntPtr, void *, float) = nullptr;

VstIntPtr jov6Dispatcher(AEffect *e, VstInt32 opcode, VstInt32 index, VstIntPtr value, void *ptr, float opt)
{
	Jovian6Plugin *p = static_cast<Jovian6Plugin *>(e->object);
	if (opcode == effSetChunk && p)
		return p->setChunk(e, value, ptr, g_origDispatcher);
	if (opcode == effSetProgram && p) {
		const int prev = p->currentProgram();
		const VstIntPtr r = g_origDispatcher(e, opcode, index, value, ptr, opt);
		p->programPicked(prev, int(value));
		return r;
	}
	return g_origDispatcher(e, opcode, index, value, ptr, opt);
}
} // namespace

extern "C" MPC_EXPORT AEffect *VSTPluginMain(audioMasterCallback host)
{
	if (host != nullptr && host(nullptr, audioMasterVersion, 0, 0, nullptr, 0.0f) == 0)
		return nullptr; // host is VST1 only
	AEffect *e = mpc::detail::createEffect(new Jovian6Plugin(), host);
	if (e && !g_origDispatcher)
		g_origDispatcher = e->dispatcher;
	if (e)
		e->dispatcher = jov6Dispatcher;
	return e;
}
