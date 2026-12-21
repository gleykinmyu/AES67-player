"""Black-box measurements. No implementation code from the DSP under test."""
import numpy as np, subprocess as sp, csv, json, wave
from pathlib import Path
from scipy.signal import resample_poly
R=Path("results")
R.mkdir(exist_ok=True)
SR=48000
modes="NHSABCDZP"
def db(x):return 20*np.log10(np.maximum(1e-12,np.abs(x)))
def amp(x):return 10**(x/20)
def run(m,x,opt="",b=480,align=True):
    n=len(x); c=1 if x.ndim==1 else x.shape[1]
    y=sp.run(["release/render",m,str(c),str(b),opt],input=np.concatenate([x,np.zeros_like(x[:min(n,240)])]).astype("<f4").tobytes(),
             stdout=sp.PIPE,stderr=sp.PIPE,check=True,timeout=3 if opt=='raw' else 25)
    a=np.frombuffer(y.stdout,"<f4").reshape((-1,)+x.shape[1:])
    return a[240:240+n] if align else a
def write(title,header,rows):
    with (R/(title+".csv")).open("w",newline="") as f:
        w=csv.writer(f,lineterminator="\n")
        w.writerow(header.split(","))
        for row in rows:w.writerow([round(float(x),7) if isinstance(x,(float,np.floating)) else x for x in row])
def tone(f,sec=1):return np.sin(2*np.pi*f*np.arange(round(SR*sec))/SR)
def clip(name,n):
    with wave.open("inputs/"+name+".wav") as f:return np.frombuffer(f.readframes(n),"<i2")/32768
def pk(x):return np.abs(x).max()
def tp(x):return db(pk(resample_poly(x.astype(float),8,1,window=("kaiser",10))))
levels=np.unique(np.round(np.r_[np.arange(-60,-6),np.arange(-6,1.01,.1),np.arange(2,25)],2))
x=(amp(levels[:,None])*tone(1000,.2)).ravel()
static=[];dist=[];spectra=[];trans=[];dynamic=[];stress=[];isolation=[];isp=[];toggle=[];waveforms=[]
test={}
for m in modes:
    out=run(m,x).reshape(len(levels),-1)[:,-2400:]
    a=db(np.abs(out).max(axis=1))
    for v,z,y in zip(levels,a,out):
        static.append([m,v,z,v-z,z-v,db(np.sqrt(np.mean(y**2)))])
    s=test[m]={}
    s["onset_0.01dB"]=float(levels[np.argmax(levels-a>.01)]) if np.any(levels-a>.01) else None
    if m=="A":s["knee_delta"]=float(pk(run(m,x,"knee")-run(m,x)))
    for v in [-20,6]:
        for f in [20,50,100,400,1000,5000,10000,15000,20000,0]:
            src=amp(v)*(tone(f) if f else (.8*tone(60)+.2*tone(7000)))
            y=run(m,src)[-24000:].astype(float)
            q=abs(np.fft.rfft(y))/12000
            base=q[f//2] if f else np.hypot(q[30],q[3500])
            harmonics=q[f:-1:f//2] if f else []
            if f in (0,1000) and v==6:
                for j in np.argsort(q)[-40:]:spectra.append([m,f,j*2,db(q[j])])
                if f: 
                    for j,k in enumerate(y[:144]):waveforms.append([m,j,k])
            if f:q[f//2]=0
            else:q[[30,3500]]=0
            dist.append([m,v,f,db(np.linalg.norm(harmonics)/base) if len(harmonics) else "",
                         db(np.linalg.norm(q[1:-1])/base),db(q[1:-1].max()/base),
                         db(np.linalg.norm(q[[3470,3530,3440,3560]])/q.dtype.type(base)) if not f else ""])
    for label,arr in [("quarter",amp(-1)*np.sqrt(2)*np.sin(np.arange(24000)*np.pi/2+np.pi/4)),
                      ("hot",4*np.sin(np.arange(24000)*np.pi/2+np.pi/4)),("noise",np.random.default_rng(4).uniform(-4,4,48000))]:
        y=run(m,arr);isp.append([m,label,db(pk(y)),tp(y),tp(y)+1])
    for label,width in [("pulse",1),("burst",96),("step",48000),("train",1)]:
        src=np.full(96000+width,.1);i=4800;src[i:i+width]=4
        if label=="train":src[i+np.array([1,48,239,240,479,480,481,2000,4800])]=4
        y=run(m,src);g=y/src
        attack=np.flatnonzero(g[:i]<g[0]-.001)
        tail=g[i+width:]
        release=np.flatnonzero(tail>g[i+width-1]+.001)
        low=np.flatnonzero(tail<amp(-.1))
        recover=(low[-1]+1)/48 if len(low) else 0
        dynamic.append([m,label,(i-attack[0])/48 if len(attack) else 0,release[0]/48 if len(release) else "",
                        recover,db(pk(y))+1,db(g[-1]),db(g[i]),pk(np.diff(g))])
        if label in ("pulse","step"):
            for j in np.r_[np.arange(i-288,i+min(width,288),6),np.arange(i+width,len(g),240)]:
                trans.append([m,label,(j-i)/48,g[j],y[j]])
    if m not in "ABCDZP":continue
    src=np.zeros(48000);src[[0,479,480,1919,1920,47999]]=16
    for b in (48,96,240,480,960,1920):
        full=run(m,src,b=b,align=False)
        nz=np.flatnonzero(abs(full)>1e-8)
        stress.append([m,"edge"+str(b),db(pk(full))+1,int(nz[0]),len(nz),int(nz[-1]-47999)])
    for val in [0,1e-40,1e-12,2,4,8,16]:
        a=np.full(48000,float(val)); y=run(m,a)
        stress.append([m,str(val),db(pk(y))+1,"",int(np.isfinite(y).sum()),""])
    for name,v in [("nan",np.nan),("inf",np.inf),("minusinf",-np.inf)]:
        for opt in ["raw",""]:
            src=np.full(96000,.1);src[479]=v
            try:
                y=run(m,src,opt)
                stress.append([m,name+(opt or "guard"),db(pk(y)),"",int(np.isfinite(y).sum()),float(y[-1])])
            except (sp.TimeoutExpired,sp.CalledProcessError) as e:stress.append([m,name+opt,type(e).__name__,"","",""])
    for c in [1,4,8,16,32,64]:
        x1=np.zeros((48000,c));x1[:,0]=tone(1000)*amp(12)
        if c>=4:x1[:,1:4]=np.stack([tone(400)*.1,clip("speech0",48000),clip("music0",48000)],1)
        y=run(m,x1);x1[:,0]=0;ref=run(m,x1)
        isolation.append([m,c,db(pk(y[:,0])),pk(y[:,1:]-ref[:,1:]) if c>1 else "",pk(y[:,4:]) if c>4 else ""])
    for opt in ["change","toggle",""]:
        src=np.full(48000,4.)
        y=run(m,src,opt)
        toggle.append([m,opt or "fixed",db(pk(y)),pk(np.diff(y)),float(y[-1])])
for name,head,data in [
 ("static","mode,input_db,output_db,gr_db,deviation_db,rms_db",static),
 ("dynamic","mode,test,anticipation_ms,hold_ms,recovery_0.1_ms,excess_db,last_gain_db,first_gain_db,max_gain_step",dynamic),
 ("transients","mode,test,ms,gain,output",trans),("truepeak","mode,test,sample_db,tp_db,excess_db",isp),
 ("distortion","mode,input_db,hz,thd_db,residual_db,spur_db,imd_db",dist),
 ("spectrum","mode,tone_hz,hz,db",spectra),("wave","mode,sample,value",waveforms),
 ("stress","mode,test,excess_or_peak_db,delay_first,count,delay_last_or_recovery",stress),
 ("isolation","mode,channels,ch1_db,delta,silence",isolation),
 ("changes","mode,test,peak_db,max_jump,final",toggle)]:write(name,head,data)
(R/"dsp.json").write_text(json.dumps(test,indent=2)+"\n")
