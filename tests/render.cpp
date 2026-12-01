// Offline checks of the engine (no plugin): renders a few workloads to WAV, reports levels, the VCF solver's
// convergence and the time per second of audio.
//   c++ -O2 -std=c++17 -Isrc tests/render.cpp -o build/render && build/render build/renders [fs] [eco]
#include "jp6/engine.h"

#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

using namespace jp6;

static void wav(const std::string &path, const std::vector<float> &x, int fs)
{
	FILE *f = std::fopen(path.c_str(), "wb");
	if (!f)
		return;
	const int n = int(x.size());
	auto u32 = [&](uint32_t v) { std::fwrite(&v, 4, 1, f); };
	auto u16 = [&](uint16_t v) { std::fwrite(&v, 2, 1, f); };
	std::fwrite("RIFF", 1, 4, f);
	u32(36 + n * 2);
	std::fwrite("WAVEfmt ", 1, 8, f);
	u32(16);
	u16(1);
	u16(1);
	u32(fs);
	u32(fs * 2);
	u16(2);
	u16(16);
	std::fwrite("data", 1, 4, f);
	u32(n * 2);
	for (float v : x) {
		const int s = int(std::lround(std::max(-1.f, std::min(1.f, v)) * 32767));
		u16(uint16_t(int16_t(s)));
	}
	std::fclose(f);
}

struct Note {
	double t, len;
	int note;
};

static std::vector<float> run(Engine &e, double fs, const std::vector<Note> &notes, double seconds, double *cpu)
{
	const int block = 256;
	const int n = int(seconds * fs);
	std::vector<float> out(size_t(n), 0.f);
	std::vector<Event> ev;
	auto t0 = std::chrono::steady_clock::now();
	for (int at = 0; at < n; at += block) {
		const int len = std::min(block, n - at);
		ev.clear();
		for (const Note &no : notes) {
			const int on = int(no.t * fs), off = int((no.t + no.len) * fs);
			if (on >= at && on < at + len) {
				Event x;
				x.frame = on - at;
				x.b[0] = 0x90;
				x.b[1] = uint8_t(no.note);
				x.b[2] = 100;
				ev.push_back(x);
			}
			if (off >= at && off < at + len) {
				Event x;
				x.frame = off - at;
				x.b[0] = 0x80;
				x.b[1] = uint8_t(no.note);
				ev.push_back(x);
			}
		}
		std::sort(ev.begin(), ev.end(), [](const Event &a, const Event &b) { return a.frame < b.frame; });
		e.render(out.data() + at, len, ev.data(), int(ev.size()));
	}
	*cpu = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() / seconds;
	return out;
}

int main(int argc, char **argv)
{
	const std::string dir = argc > 1 ? argv[1] : "build/renders";
	const double fs = argc > 2 ? std::atof(argv[2]) : 48000;
	const bool eco = argc > 3 && std::atoi(argv[3]);
	std::system(("mkdir -p '" + dir + "'").c_str());
	struct Case {
		const char *name;
		void (*setup)(Patch &);
		std::vector<Note> notes;
		double secs;
	};
	std::vector<Note> chord = {{0.1, 2.0, 48}, {0.1, 2.0, 55}, {0.1, 2.0, 60}, {0.1, 2.0, 64}, {0.1, 2.0, 67}, {0.1, 2.0, 72}};
	std::vector<Note> seq;
	for (int i = 0; i < 16; ++i)
		seq.push_back({0.1 + i * 0.15, 0.1, 36 + (i * 7) % 24});
	std::vector<Case> cases = {
		{"saw_open", [](Patch &p) { p.vcfFreq = 1.0f; }, {{0.1, 1.0, 48}}, 1.6},
		{"saw_sweep_res", [](Patch &p) { p.vcfFreq = 0.45f; p.vcfRes = 0.85f; p.vcfEnv = 0.4f; p.e2d = 0.5f; p.e1d = 0.6f; p.e1s = 0; p.vcfEnvSrc = 0; }, seq, 2.8},
		{"chord6_poly", [](Patch &p) { p.vcfFreq = 0.6f; p.vcfRes = 0.3f; p.v2Pulse = true; p.v2Saw = false; p.pw = 0.3f; p.pwm = 0.4f; p.lfoRate = 0.4f; p.e2a = 0.3f; p.e2r = 0.5f; }, chord, 3.0},
		{"selfosc", [](Patch &p) { p.vcfFreq = 0.55f; p.vcfRes = 1.0f; p.mix = 0.5f; p.v1Saw = false; p.v2Saw = false; }, {{0.1, 1.0, 60}}, 1.4},
		{"sync_xmod", [](Patch &p) { p.sync = kSync1to2; p.vco2Range = 37; p.xmodManual = 0.4f; p.xmodEnv = 0.5f; p.e1d = 0.6f; p.e1s = 0.1f; p.mix = 1.0f; p.vcfFreq = 0.8f; }, {{0.1, 1.5, 48}}, 2.0},
		{"bpf_unison", [](Patch &p) { p.vcfMode = 1; p.vcfFreq = 0.6f; p.vcfRes = 0.6f; p.assign = kSoloUnison; p.detune = 0.5f; }, {{0.1, 1.0, 45}}, 1.6},
		{"hpf_square", [](Patch &p) { p.vcfMode = 2; p.vcfFreq = 0.55f; p.v1Square = true; p.v1Saw = false; }, {{0.1, 1.0, 48}}, 1.4},
		{"arp", [](Patch &p) { p.arpMode = kArpUpDown; p.arpRange = 2; p.arpRate = 0.55f; p.e2d = 0.35f; p.e2s = 0.0f; p.vcfFreq = 0.6f; }, {{0.1, 3.0, 48}, {0.1, 3.0, 52}, {0.1, 3.0, 55}}, 3.5},
	};
	double total = 0;
	for (auto &c : cases) {
		Engine e;
		e.eco = eco;
		c.setup(e.patch);
		e.prepare(fs, 256);
		double cpu = 0;
		auto out = run(e, fs, c.notes, c.secs, &cpu);
		double pk = 0, rms = 0;
		bool finite = true;
		for (float v : out) {
			finite = finite && std::isfinite(v);
			pk = std::max(pk, double(std::fabs(v)));
			rms += double(v) * v;
		}
		rms = std::sqrt(rms / out.size());
		const VcfStats st = e.vcfStats();
		std::printf("%-14s peak %6.1f dBFS  rms %6.1f dBFS  cpu %5.1f %%  vcf retried %llu failed %llu of %llu%s\n", c.name, 20 * std::log10(pk + 1e-12),
		            20 * std::log10(rms + 1e-12), cpu * 100, (unsigned long long)st.retried, (unsigned long long)st.failed,
		            (unsigned long long)st.samples, finite ? "" : "  NOT FINITE");
		total += cpu;
		wav(dir + "/" + c.name + ".wav", out, int(fs));
	}
	std::printf("mean cpu %.1f %%\n", total / cases.size() * 100);
}
