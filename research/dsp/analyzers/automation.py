"""Compare fully prepared parallel paths against the abrupt bypass reference."""
import numpy as np
import subprocess as sp, csv
from pathlib import Path
def render(x,m,opt=""):
    frames=240+len(x)
    r=sp.run(["release/render",m,"1","480",opt],input=np.r_[x,np.zeros(240)].astype("<f4").tobytes(),capture_output=True,check=True)
    return np.frombuffer(r.stdout,"<f4")[240:frames]
def ramp(a,b,t):
    alpha=np.clip((np.arange(len(a))-24000)/t,0,1)
    return a+(b-a)*alpha
x=np.full(96000,4.0)
with Path("results/automation.csv").open("w") as f:
    print("mode,path,step,peak,final",file=f)
    for mode in "ABCDP":
        wet=render(x,mode)
        dry=render(x,"N")
        reference=render(x*10**(.25),mode)*10**(-.25)
        for name,z in [("bypass_hard",ramp(wet,dry,1)),("bypass_fade",ramp(wet,dry,4800)),
                       ("cap_hard",ramp(wet,reference,1)),("cap_fade",ramp(wet,reference,4800))]:
            print(mode,name,max(abs(np.diff(z[20000:]))),max(abs(z)),z[-1],sep=",",file=f)
# Hold-off from zero, interleaved invalid bytes, and return to a bounded signal.
with Path("results/guard.csv").open("w") as f:
    print("mode,invalid_in,invalid_out,peak,final,delay",file=f)
    for mode in "ABCDP":
        bits=np.random.default_rng(67).integers(0,2**32,48000,dtype="<u4").view("<f4")
        z=render(np.r_[np.zeros(480),16.,bits,.1*np.ones(96000)],mode)
        print(mode,np.sum((~np.isfinite(bits))|(abs(bits)>32)),np.sum(~np.isfinite(z)),max(abs(z)),z[-1],np.flatnonzero(abs(z)>1e-6)[0]-480,sep=",",file=f)
