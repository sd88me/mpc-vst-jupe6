#!/usr/bin/env python3
"""The hard-driven 300 Hz resonant case (vcf_check.py case 7) against ngspice harmonic by harmonic (h1-h15, the periodic steady state)
and in the time domain over later windows (the start-up ring decaying). Run from the repo root after building build/vcf_dump."""
import sys, math, subprocess
sys.path.insert(0,'tools/spice'); import vcf_check as V
def fit(t,y,f):
    a=sum(v*math.cos(2*math.pi*f*x) for x,v in zip(t,y))*2/len(y); b=sum(v*math.sin(2*math.pi*f*x) for x,v in zip(t,y))*2/len(y)
    return complex(b,a)
mode,fc,damp,amp,f=0,300,0.1,2.0,280; secs=0.1
t,v=V.spice(V.deck(mode,fc,damp,amp,f,secs))
sel=[(x,y) for x,y in zip(t,v) if x>0.03 and x<0.1]
r=subprocess.run(['build/vcf_dump','192000',str(mode),str(fc),str(damp),str(amp),str(f),str(secs)],capture_output=True,text=True)
y=[float(l) for l in r.stdout.split()]; tt=[k/192000 for k in range(len(y))]
s2=[(x,z) for x,z in zip(tt,y) if x>0.03 and x<0.1]
tot=0
for k in range(1,16):
    a=fit([s[0] for s in sel],[s[1] for s in sel],f*k); b=fit([s[0] for s in s2],[s[1] for s in s2],f*k)
    d=abs(a-b); tot+=d*d
    print("h%-2d spice %.4f model %.4f  diff %.4f"%(k,abs(a),abs(b),d))
print("rss diff of h1-15 %.4f"%math.sqrt(tot/2))
# residual not in harmonics: interpolate and compare directly
for t0 in (0.03, 0.064, 0.085):
    ref=V.interp(t,v,[s[0] for s in s2 if s[0]>t0]); mod=[s[1] for s in s2 if s[0]>t0]
    e=math.sqrt(sum((a-b)**2 for a,b in zip(mod,ref))/len(ref)); sg=math.sqrt(sum(b*b for b in ref)/len(ref))
    print("window from %.3f s: %.1f dB"%(t0, 20*math.log10(e/sg)))
