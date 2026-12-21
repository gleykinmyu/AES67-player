from adapter import *
from generate import generate,tone,ff
import json, csv, platform,sys,wave,re
D=Path("work")
out=Path(os.getenv("RESULTS","results"))/platform.machine()
out.mkdir(exist_ok=True,parents=True)
def save(name,obj):
    (out/(name+".json")).write_text(json.dumps(obj,indent=1,ensure_ascii=False,default=lambda x:x.item(),allow_nan=False))
def peak(x):return float(np.max(np.abs(x)))
def rms(x):return float(np.sqrt(np.mean(x*x)))
def match(x,y,tol=.00005):return peak(x-y)<tol
def freq(x):
    return int(np.argmax(abs(np.fft.rfft(x)))*48000/len(x))
def path(i):return D/f"{i}.wav"
unit=np.eye(8)
def stats(x):
    return dict(zip(("min","median","p95","p99","max"),np.percentile(x,[0,50,95,99,100])))
def performance(a,b,dt,seconds):
    used=b["cpu"]-a["cpu"]
    return dict(cpu_equiv_pct=100*used/seconds,cpu_wall_pct=100*used/dt,elapsed=dt,
        switches=b["switches"]-a["switches"],system_and_cores=[round(100*(1-(d-y)/max(1,c-x)),2)
        for (x,y),(c,d) in zip(a["cores"],b["cores"])],**{k:b.get(k) for k in ("VmRSS","VmHWM","Threads","Pss")})
def run(name):
    res={f"T{i:02}":dict(status="NOT TESTED") for i in range(1,39)}
    result=dict(tests=res,formats={},perf=[],latency={},pcm={})
    def mark(i,ok,detail=""):
        res[f"T{i:02}"]=dict(status="PASS" if ok else "FAIL",detail=detail,type="OFFLINE PCM")
    def checkpoint():save(name,result)
    if name=="liq":
        probe=sp.run(["liquidsoap","--check","liquidsoap/play.liq"],capture_output=True,text=True,timeout=90)
        result["layout"]=next((s for s in probe.stderr.splitlines() if "Unsupported" in s),str(probe.returncode))
        t=time.monotonic()
        files=[D/f"out{i}.wav" for i in range(8)]
        for f in files:f.unlink(missing_ok=True)
        p=sp.Popen(["liquidsoap","liquidsoap/mono.liq"],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
        try:
            while p.poll() is None and not all(f.exists() and f.stat().st_size>10000 for f in files):
                if time.monotonic()-t>90: raise TimeoutError()
                time.sleep(.02)
            result["first_files_ms"]=(time.monotonic()-t)*1000
            a=snapshot(p.pid); t=time.monotonic(); time.sleep(3)
            b=snapshot(p.pid); dt=time.monotonic()-t
            result["perf"].append(dict(mode="8mono",**performance(a,b,dt,dt)))
        finally:
            p.terminate();p.wait(15)
        for f in files:
            with wave.open(str(f)) as w:
                x=np.frombuffer(w.readframes(48000),"<i2")/32768.
                result["pcm"][f.name]=[freq(x),peak(x),rms(x)]
        mark(4,probe.returncode==0,"8 mono files; single WAV probe: "+result["layout"])
        checkpoint()
        return
    base=name=="base"
    for n in ([0,1,4,8] if base else [0,1,4,8,16,"share"]):
        for repeat in range(3):
            count=1 if n=="share" else n
            with Engine(name,count) as e:
                mark(1,True)
                load=time.monotonic()
                for i in range(count):
                    assert e.playMusic(i,path(i),np.ones(8) if n=="share" else unit[i%8])
                setup=(time.monotonic()-load)*1000
                y=e.read(5)
                a=snapshot(e.p.pid); t=time.monotonic()
                y=e.read(200)
                dt=time.monotonic()-t
                b=snapshot(e.p.pid)
                r=dict(mode=n,rep=repeat,start_ms=e.start,load_ms=setup,**performance(a,b,dt,2))
                result["perf"].append(r)
                if repeat==0:
                    expected=np.zeros(y.shape)
                    for i in range(count):
                        expected+=tone(i,len(y))[:,None]*(np.ones(8) if n=="share" else unit[i%8])
                    err=peak(y-expected)
                    result["pcm"][str(n)]=dict(hz=[freq(c) for c in y.T],peak=np.max(abs(y),axis=0).tolist(),
                        rms=np.sqrt(np.mean(y*y,axis=0)).tolist(),error=err)
                    if n!=4:mark({0:2,1:3,8:4,16:5,"share":6}[n],err<.00008 if n else err==0,err)
            checkpoint()
    print(name,"matrix",flush=True)
    with Engine(name,1) as e:
        for f in ("0.wav","24.wav","32.wav","float.wav","a.flac","a.mp3","a.m4a","a.ogg","a.opus","a.aiff","44100.wav","96000.wav"):
            n=e.loadFile(0,D/f)
            z=result["formats"][f]=dict(length=n)
            if n<0:continue
            e.setRoute(0,unit[0])
            x=e.read(12)[960:,0]
            z.update(hz=freq(x),peak=peak(x),rms=rms(x))
            if e.playAt(0,96000):
                y=e.read(10)[:,0]
                z.update(seek_hz=freq(y),seek_rms=rms(y))
            e.stop(0)
        ok=lambda f: result["formats"][f].get("hz")==400
        mark(23,ok("a.flac") and ok("a.mp3"),"WAV -> FLAC -> MP3")
        checkpoint()
        if not base:
            e.loadPlaylist([(D/"120min.flac",7200*48000)])
            if (D/"120min.flac").exists():
                try:
                    pos=e.playRandom(0,random.Random(67))
                    e.setRoute(0,unit[0])
                    y=e.read(101)[:,0]
                    delta=(-pos)%48000
                    mark(15,abs(y[delta]-(1+(pos+delta)//48000)/8192)<.0001 and abs(y).argmax()==delta,
                        [pos,delta,int(abs(y).argmax()),float(y[delta])])
                except ValueError: mark(15,False,"seek")
                e.stop(0)
    with Engine(name,2) as e:
        e.playMusic(0,path(0),unit[0])
        e.read(3)
        for test,bad in [(24,"missing.wav"),(25,"bad.wav")]:
            mark(test,e.loadFile(1,D/bad)<0 and match(e.render()[:,0],tone(0,480)))
        e.playMessage(1,D/"m100.wav",unit[1])
        x=e.read(3)
        mark(18,match(x[:,0],tone(0,len(x))) and peak(x[:,1])>.12)
        duplicate=e.playMessage(1,D/"m100.wav",unit[1])
        y=e.read(8)
        mark(14,not duplicate and peak(y[-480:,1])==0 and peak(y[-960:-480,1])>.08)
        mark(12,match(y[:,0],tone(0,len(y))) and peak(y[-480:,1])==0)
        e.stop(1)
        e.playMessage(1,path(1),unit[1])
        a=e.read(2); e.stop(1); b=e.render()
        mark(19,peak(a[:,1])>.12 and peak(b[:,1])==0 and match(b[:,0],tone(0,480)))
        e.setGain(0,.5); a=e.read(2)
        mark(17,match(a[-480:,0],tone(0,480)*.5))
        if not base:
            e.setGain(0,1)
            e.setRoute(0,np.arange(1,9)/8)
            x=e.render()
            mark(8,match(x,tone(0,480)[:,None]*np.arange(1,9)/8))
            e.setMute(0,2,True); y=e.render()
            mark(20,peak(y[:,2])==0 and match(x[:,:2],y[:,:2]))
            e.stop(0)
            e.playMusic(0,D/"noise.wav",unit[0])
            e.read(5);e.pause(0);x=e.read(5);e.resume(0);y=e.read(5)
            with wave.open(str(D/"noise.wav")) as w:
                target=np.frombuffer(w.readframes(48000),"<i2")/32768.
            mark(16,peak(x)==0 and match(y[:,0],target[2400:4800]),peak(y[:,0]-target[2400:4800]))
    checkpoint()
    if not base:
        with Engine(name,8) as e:
            for i in range(8):e.playMusic(i,path(0),unit[0]*2)
            x=e.read(4)
            result["overload"]=peak(x)
            mark(7,match(x[:,0],tone(0,len(x))*16,.001) and peak(x[:,1:])==0,peak(x))
        with Engine(name,3) as e:
            e.playMusic(0,path(0),np.ones(8))
            e.setDucking(0,0,[1,2])
            e.playMessage(1,path(1),unit[0])
            x=e.read(30)
            e.playMessage(2,path(2),unit[0])
            y=e.read(5)
            e.stop(1)
            z=e.read(10)
            e.stop(2)
            tail=e.read(185)
            audio=np.vstack([x,y,z,tail])
            keep=match(audio[:,1:],tone(0,len(audio))[:,None])
            amp=audio[:,0].reshape(-1,480)@tone(0,480)/np.sum(tone(0,480)**2)
            result["duck"]=amp.round(5).tolist()
            mark(9,keep and match(y[:,0],tone(0,len(y))*.1+tone(1,len(y))+tone(2,len(y)),.0001))
            expected=np.r_[np.linspace(.955,.1,20),np.full(55,.1),np.linspace(.106,1,150),np.ones(5)]
            mark(10,keep and match(amp,expected,.001),peak(amp-expected))
            mark(11,keep and match(amp[35:45],.1,.001))
            mark(38,keep and peak(x[:,0]-x[:,1])>.1)
    checkpoint()
    with Engine(name,1) as e:
        mem=[]
        lat={"start":[],"gain":[],"stop":[]}
        ok=True
        for i in range(1000):
            if i%100==0:mem.append(snapshot(e.p.pid)["VmRSS"])
            if e.loadFile(0,path(0))<0: raise ValueError("open")
            for key,g in zip(lat,[1,.5,0]):
                t=e.setRoute(0,unit[0]*g)
                y=e.render()
                if base and key!="start": y=e.render()
                elapsed=(e.received-t)/1e6
                expected=tone(0,480)*g
                if key=="start" and base: expected*=.5-.5*np.cos(np.linspace(0,np.pi,480))
                good=match(y[:,0],expected) and peak(y[:,1:])==0
                if good:lat[key].append(elapsed)
                ok &= good
            e.stop(0)
        mark(33,ok,sum(map(len,lat.values())))
        result["rss_100"]=mem
        result["latency"]={k:dict(n=len(x),**stats(x)) for k,x in lat.items() if x}
        checkpoint()
    print(name,"done",flush=True)
if __name__=="__main__":
    if not path(0).exists():generate(True)
    for name in sys.argv[1:] or ["base","ma","gst","liq"]:run(name)
