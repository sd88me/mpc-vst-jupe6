// Renders the VCF (src/jp6/vcf.h) for tools/spice/vcf_check.py: a sine into the filter at a fixed I_ABC and damping, one value per line.
//   vcf_dump FS MODE HZ_CUTOFF DAMP AMP SIG_HZ SECONDS
#include "jp6/vcf.h"
#include <cstdio>
#include <cstdlib>
int main(int argc, char **argv)
{
	if (argc < 8)
		return 1;
	const double fs = atof(argv[1]), fc = atof(argv[3]), damp = atof(argv[4]), amp = atof(argv[5]), f = atof(argv[6]), secs = atof(argv[7]);
	jp6::Vcf v;
	v.prepare(fs);
	v.setMode(atoi(argv[2]));
	const double i = jp6::Vcf::iAbcFor(fc);
	const int n = int(secs * fs);
	for (int k = 0; k < n; ++k) {
		const double in = amp * std::sin(2 * M_PI * f * k / fs);
		printf("%.9g\n", v.tick(in, i, damp));
	}
	fprintf(stderr, "iabc %.6g retried %llu failed %llu\n", i, (unsigned long long)v.stats().retried, (unsigned long long)v.stats().failed);
}
