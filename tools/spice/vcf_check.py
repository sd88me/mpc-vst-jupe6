#!/usr/bin/env python3
"""The VCF (src/jp6/vcf.h) against ngspice: the same circuit as a netlist (behavioural OTAs with the chip's tanh law and gain drift, the
buffers' knee, the summer's rail, the D10A / D11A pair as real diodes), driven by a sine; the solver's output at the plugin's rates
against ngspice's at a 20 ns step. Reports the RMS difference in dB under the signal, per case.
    python3 tools/spice/vcf_check.py          (needs build/vcf_dump and ngspice: ~/.local/bin/ngspice, the analogspice Docker image)"""
import math, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VT, C, ATT, ATTQ = 0.025693, 330e-12, 1 / 62.0, 1 / 62.0
G1, GE = 1.02213, 1.433e-3
TOP, KNEE, RAIL = 2.5, 0.3, 6.1
IS, N, RD, DIV = 2.52e-9, 1.752, 10e3, 0.25
CHI, CLO, RV = 7.3 - 0.65, -7.3 + 0.65, 4 * 0.025693


def iabc_for(hz):
    i = 2 * math.pi * hz * 2 * VT * C / ATT
    for _ in range(3):
        i = 2 * math.pi * hz * 2 * VT * C / (ATT * (G1 - GE * math.log(max(i, 1e-12) / 1e-6)))
    return i


def deck(mode, fc, damp, amp, f, secs):
    i = iabc_for(fc)
    g = G1 - GE * math.log(i / 1e-6)
    comp = 0.5 * (1 + min(max(damp / 1.414, 0), 1))
    si = 2 * VT / ATT
    sq = 2 * VT / ATTQ
    buf = lambda n: "(0.5*(v(%s)+%g-sqrt((v(%s)-%g)^2+%g)))" % (n, TOP, n, TOP, KNEE * KNEE)
    op = lambda e: "(abs(%s)<%g ? (%s) : sgn(%s)*(%g+tanh(abs(%s)-%g)))" % (e, RAIL - 1, e, e, RAIL - 1, e, RAIL - 1)
    # the output mirrors near the rails (vcf.h mirror()): the fraction of the OTA current that reaches CAP
    def mir(t, c):
        a = "(0.5*(1+tanh(%s*20)))" % t
        su = "(1/(1+exp(-(%g-v(%s))/%g)))" % (CHI, c, RV)
        sd = "(1/(1+exp(-(v(%s)-%g)/%g)))" % (c, CLO, RV)
        return "(%s*%s+(1-%s)*%s)" % (a, su, a, sd)
    lines = ["* jp6 vcf", "Vin in 0 SIN(0 %g %g)" % (amp, f)]
    for k, src in ((1, "v(in)*%g" % comp), (2, "v(d)/%g*%g" % (DIV, comp))):
        bp, lp = buf("c%da" % k), buf("c%db" % k)
        hp_in = "(%s-%s-%g*%g*tanh(%g*%s/%g))" % (src, lp, damp, sq, ATTQ, bp, 2 * VT)
        lines += ["Bhp%d hp%d 0 V=%s" % (k, k, op(hp_in)),
                  "Bo%da 0 c%da I=%g*tanh(%g*v(hp%d)/%g)*%s" % (k, k, i * g, ATT, k, 2 * VT, mir("tanh(%g*v(hp%d)/%g)" % (ATT, k, 2 * VT), "c%da" % k)),
                  "Bo%db 0 c%db I=%g*tanh(%g*%s/%g)*%s" % (k, k, i * g, ATT, bp, 2 * VT, mir("tanh(%g*%s/%g)" % (ATT, bp, 2 * VT), "c%db" % k)),
                  "C%da c%da 0 %g" % (k, k, C), "C%db c%db 0 %g" % (k, k, C),
                  "Bbp%d bp%d 0 V=%s" % (k, k, bp), "Blp%d lp%d 0 V=%s" % (k, k, lp)]
        if k == 1:
            out1 = "hp1" if mode != 0 else "lp1"
            lines += ["Bdv dv 0 V=v(%s)*%g" % (out1, DIV), "Rd dv d %g" % RD, "D1 d 0 dm", "D2 0 d dm", ".model dm D(IS=%g N=%g)" % (IS, N)]
    out = "hp2" if mode == 2 else "lp2"
    lines += [".options reltol=1e-6 abstol=1e-15 vntol=1e-9 method=gear", ".tran 50n %g 0 50n uic" % secs,
              ".control", "run", "wrdata /tmp/vcfout v(%s)" % out, ".endc", ".end"]
    return "\n".join(lines) + "\n"


def spice(text):
    d = tempfile.mkdtemp(dir=os.path.join(ROOT, "build"))
    p = os.path.join(d, "vcf.cir")
    open(p, "w").write(text.replace("/tmp/vcfout", os.path.join(d, "out.txt")))
    r = subprocess.run(["ngspice", "-b", p], capture_output=True, text=True, cwd=d)
    t, v = [], []
    for line in open(os.path.join(d, "out.txt")):
        a = line.split()
        t.append(float(a[0])); v.append(float(a[1]))
    return t, v


def interp(t, v, x):
    lo, hi = 0, len(t) - 1
    out = []
    j = 0
    for xx in x:
        while j < len(t) - 2 and t[j + 1] < xx:
            j += 1
        a = (xx - t[j]) / (t[j + 1] - t[j]) if t[j + 1] > t[j] else 0
        out.append(v[j] + a * (v[j + 1] - v[j]))
    return out


CASES = [  # mode, cutoff, damp, amplitude, signal Hz
    (0, 1000, 1.414, 0.5, 300), (0, 1000, 0.3, 0.5, 900), (0, 2000, 0.05, 1.5, 1900), (1, 1500, 0.3, 1.0, 1400),
    (2, 800, 0.5, 1.0, 1200), (0, 5000, 0.3, 3.0, 2000), (0, 300, 0.1, 2.0, 280)]


def fit(ts, ys, f):
    a = sum(v * math.cos(2 * math.pi * f * x) for x, v in zip(ts, ys)) * 2 / len(ys)
    b = sum(v * math.sin(2 * math.pi * f * x) for x, v in zip(ts, ys)) * 2 / len(ys)
    return math.hypot(a, b), math.atan2(a, b)


def main():
    secs = 0.05   # long enough for a Q of 50 to settle: the comparison window is the last 20 ms
    worst = -999
    print("%-4s %7s %6s %5s %6s   %s" % ("mode", "cutoff", "damp", "amp", "sig", "error under signal (dB) at fs = 48k / 96k / 192k"))
    for mode, fc, damp, amp, f in CASES:
        t, v = spice(deck(mode, fc, damp, amp, f, secs))
        res = []
        for fs in (48000, 96000, 192000):
            r = subprocess.run([os.path.join(ROOT, "build", "vcf_dump"), str(fs), str(mode), str(fc), str(damp), str(amp), str(f), str(secs)],
                               capture_output=True, text=True)
            y = [float(l) for l in r.stdout.split()]
            n0 = int(len(y) * 0.6)   # past the start-up (a high Q rings for tens of ms)
            x = [k / fs for k in range(n0, len(y))]
            ref = interp(t, v, x)
            e = math.sqrt(sum((a - b) ** 2 for a, b in zip(y[n0:], ref)) / len(ref))
            s = math.sqrt(sum(b * b for b in ref) / len(ref))
            db = 20 * math.log10(e / s + 1e-12)
            res.append(db)
            if fs == 96000:
                worst = max(worst, db)
        print("%-4d %7d %6.3f %5.1f %6d   %s" % (mode, fc, damp, amp, f, "  ".join("%7.1f" % d for d in res)))
    print("worst at 96 kHz (HQ at 48k): %.1f dB" % worst)


if __name__ == "__main__":
    main()
