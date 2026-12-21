from run import *
import tempfile,shutil,hashlib
def ffpcm(x,flt):
    cmd=["ffmpeg","-nostdin","-hide_banner","-f","f32le","-ar","48000","-ac","1","-i","pipe:0","-af",flt,"-f","f32le","pipe:1"]
    p=sp.run(cmd,input=x.astype("<f4").tobytes(),capture_output=True,check=True)
    return np.frombuffer(p.stdout,"<f4"),p.stderr.decode()
def loud(x):
    return float(re.findall(r"I:\s+([-0-9.]+) LUFS",ffpcm(x,"ebur128")[1])[-1])
def measure(name):
    result={}
    def mark(n,ok,detail):
        result[f"T{n}"]=dict(status="PASS" if ok else "FAIL",type="OFFLINE PCM",detail=detail)
    base=name=="base"
    with Engine(name,2) as e:
        e.playMusic(0,path(0),unit[0])
        x=e.read(200)[:,0]
        before=loud(x)
        e.setGain(0,10**((-23-before)/20))
        after=loud(e.read(200)[:,0])
        mark(32,abs(after+23)<.2,[before,after])
        if not base:
            e.setGain(0,6)
            e.playMessage(1,path(0),unit[0]*6)
            y=e.read(50)[:,0]
            z,_=ffpcm(y,"alimiter=limit=0.8:attack=5:release=100:level=0:latency=1")
            result["external_limiter"]={"in":peak(y),"out":peak(z),"frames":len(z)}
            mark(31,False,"alimiter: lookahead, no adjustable soft knee")
    if not base:
        with Engine(name,2) as e:
            e.playMessage(0,path(0),unit[0])
            fade=[e.render() for _ in range(2)]
            for g in np.linspace(1,0,21)[1:]:
                e.setGain(0,g)
                fade.append(e.render())
            e.playMessage(0,path(1),unit[0]*0)
            for g in np.linspace(0,1,21)[1:]:
                e.setGain(0,g); fade.append(e.render())
            y=np.vstack(fade)[:,0]
            mark(13,False,dict(max_step=peak(np.diff(y)),reason="block fades only, no automatic replacement ramp"))
            e.stop(0)
            e.loadPlaylist([(D/"m100.wav",4800),(D/"m100.wav",4800)])
            def cycle():
                blocks=[]
                for f,n in e.items:
                    e.stop(0)
                    e.playMusic(0,f,unit[0])
                    blocks.append(e.read(n//480))
                return np.vstack(blocks)[:,0]
            a=cycle()
            b=cycle()
            mark(22,match(np.r_[a,b],tone(0,19200)),peak(a-b))
            tail=e.read(5)
            mark(21,match(a,tone(0,9600)) and peak(tail)==0,peak(tail))
        with tempfile.TemporaryDirectory(dir="work") as tmp, Engine(name,2) as e:
            p=Path(tmp)/"short.wav"
            shutil.copy(path(1),p)
            e.playMusic(0,path(0),unit[0])
            e.playMessage(1,p,unit[1])
            a=e.read(3)
            with p.open("r+b") as f: f.truncate(0)
            y=e.read(250)
            mark(26,match(y[:,0],tone(0,len(y))) and peak(y[-480:,1])==0 and peak(a[:,1])>.12,"truncated isolated file")
    for n in (35,36):
        with tempfile.TemporaryDirectory(dir="work") as tmp, Engine(name,8) as e:
            for i in range(8):e.playMusic(i,path(i),unit[i])
            e.read(5)
            cmd=["python3","-c","while True: pass"] if n==35 else ["python3","-c",
                "import os,sys\nf=open(sys.argv[1],'wb')\nb=bytes(65536)\nwhile True: f.seek(0); f.write(b); f.flush(); os.fsync(f)",tmp+"/stress"]
            p=sp.Popen(cmd)
            try:
                start=time.monotonic(); y=e.read(200);elapsed=time.monotonic()-start
                err=max(peak(y[:,i]-tone(i,len(y))) for i in range(8))
                mark(n,err<.00005 and p.poll() is None,[err,elapsed,"CPU" if n==35 else "scratch fsync"])
            finally:p.terminate();p.wait()
    save("extra-"+name,result)
for name in sys.argv[1:]:
    measure(name)
    print(name,"extra done",flush=True)
