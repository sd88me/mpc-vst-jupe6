// Device CPU bench of the engine (no plugin layer): 48 kHz, 128-sample blocks (the MPC's), per workload the mean and worst block as a
// share of the block's real time. Run pinned: taskset -c 5 ./jv6bench  (Live III: cores 4-7 A76, 0-3 A55).
#include "jp6/engine.h"
#include <chrono>
#include <cstdio>
#include <vector>
using namespace jp6;
struct W { const char *name; void (*setup)(Patch &); std::vector<int> notes; bool sweep; };
int main()
{
	const double fs = 48000; const int B = 128, blocks = int(8.0 * fs / B);
	std::vector<W> ws = {
		{"1 voice saw", [](Patch &p) { p.vcfFreq = 0.6f; }, {48}, false},
		{"6 voices pad", [](Patch &p) { p.vcfFreq = 0.55f; p.vcfRes = 0.3f; p.v2Saw = true; p.mix = 0.5f; p.pwm = 0.4f; }, {48, 55, 60, 64, 67, 72}, false},
		{"6 voices res+sweep", [](Patch &p) { p.vcfFreq = 0.4f; p.vcfRes = 0.85f; p.v2Pulse = true; p.mix = 0.5f; }, {48, 55, 60, 64, 67, 72}, true},
		{"6 voices sync+xmod", [](Patch &p) { p.sync = kSync1to2; p.xmodManual = 0.5f; p.vco2Range = 37; p.mix = 0.6f; p.vcfFreq = 0.7f; }, {48, 55, 60, 64, 67, 72}, true},
	};
	for (int eco = 0; eco < 2; ++eco)
		for (auto &w : ws) {
			Engine e; e.eco = eco; w.setup(e.patch); e.prepare(fs, B);
			std::vector<float> out(B);
			double sum = 0, worst = 0;
			for (int b = 0; b < blocks; ++b) {
				Event ev[8]; int n = 0;
				if (b == 4) for (int k : w.notes) { ev[n].frame = 0; ev[n].b[0] = 0x90; ev[n].b[1] = uint8_t(k); ev[n].b[2] = 100; ++n; }
				if (w.sweep) e.patch.vcfFreq = 0.35f + 0.4f * float(0.5 + 0.5 * std::sin(b * 0.01));
				auto t0 = std::chrono::steady_clock::now();
				e.render(out.data(), B, ev, n);
				double t = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count() / (B / fs);
				if (b > 8) { sum += t; worst = std::max(worst, t); }
			}
			std::printf("%-4s %-20s mean %5.1f %%  worst block %5.1f %%\n", eco ? "ECO" : "HQ", w.name, 100 * sum / (blocks - 9), 100 * worst);
		}
}
