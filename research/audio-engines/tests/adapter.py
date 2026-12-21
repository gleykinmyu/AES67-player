"""Block synchronous test controller. No hardware or production sockets."""
import subprocess as sp, time, random, os, signal
from pathlib import Path
import numpy as np

def snapshot(pid):
    p=Path(f"/proc/{pid}")
    status={k:int(v.split()[0]) for k,v in (line.split(":",1) for line in
        (p/"status").read_text().splitlines()) if k in ("VmRSS","Threads","VmHWM")}
    try:
        status["Pss"]=int((p/"smaps_rollup").read_text().split("\nPss:")[1].split()[0])
    except (OSError,IndexError): pass
    status["switches"]=sum(int(line.split()[1]) for t in (p/"task").glob("*/status")
        for line in t.read_text().splitlines() if "ctxt_switches" in line)
    status["cpu"]=sum(map(int,(p/"stat").read_text().split()[13:15]))/os.sysconf("SC_CLK_TCK")
    status["cores"]=[]
    for line in Path("/proc/stat").read_text().splitlines():
        if line.startswith("cpu"):
            v=list(map(int,line.split()[1:9]))
            status["cores"].append((sum(v),v[3]+v[4]))
    return status

class Engine:
    def __init__(self,name,n):
        self.name=name
        self.state={}
        self.ducks={}
        self.levels=[]
        self.frame=0
        start=time.monotonic_ns()
        self.p=sp.Popen((["python3","reference/main.py"] if name=="base" else
            ["work/"+name,str(max(n,1))]),stdin=sp.PIPE,stdout=sp.PIPE)
        if self.p.stdout.readline()!=b"ready\n": raise RuntimeError(name)
        self.start=(time.monotonic_ns()-start)/1e6
    def cmd(self,*args,pcm=False):
        self.p.stdin.write((" ".join(map(str,args))+"\n").encode())
        self.p.stdin.flush()
        if pcm:
            size=11528 if self.name=="base" else 15368
            b=self.p.stdout.read(size)
            if len(b)!=size: raise RuntimeError("short block")
            if self.name=="base":
                x=np.frombuffer(b,"u1",offset=8).reshape(-1,3).astype("i4")
                y=((x[:,0]<<8)+(x[:,1]<<16)+(x[:,2]<<24)).astype("f4")/np.float32(2147483648)
                return y.reshape(480,8)
            return np.frombuffer(b,"<f4",offset=8).reshape(480,8)
        return int(self.p.stdout.readline())
    def close(self):
        if self.p.poll() is None:
            self.p.stdin.write(b"quit\n")
            self.p.stdin.flush()
            try: self.p.wait(4)
            except sp.TimeoutExpired: self.p.kill(); self.p.wait()
    def loadFile(self,i,path):
        if any(x.isspace() for x in str(path)): raise ValueError(path)
        n=self.cmd("loadFile",i,path)
        if n>=0: self.state[i]=dict(path=str(path),pos=0,length=n,gain=1.,route=np.zeros(8),paused=False)
        return n
    def loadPlaylist(self,items):
        self.items=items # (path, length in frames)
    def playRandom(self,i,rng=random):
        t=rng.randrange(sum(n for _,n in self.items))
        for path,n in self.items:
            if t<n:
                if self.loadFile(i,path)<0 or not self.playAt(i,t): raise ValueError(path)
                return t
            t-=n
    def playAt(self,i,t):
        if self.cmd("playAt",i,t)==1:
            self.state[i]["pos"]=t
            return True
        return False
    def playMessage(self,i,path,route):
        if i in self.state and self.state[i]["path"]==str(path) and self.active(i): return False
        if self.loadFile(i,path)<0: return False
        self.setRoute(i,route)
        return True
    playMusic=playMessage
    def active(self,i):
        s=self.state.get(i)
        return s and not s["paused"] and s["pos"]<s["length"]
    def setRoute(self,i,route):
        self.state[i]["route"]=np.array(route,dtype=float)
        return self.update(i)
    def setRouteGain(self,i,ch,g):
        self.state[i]["route"][ch]=g
        return self.update(i)
    def setMute(self,i,ch,value):
        self.state[i].setdefault("mute",np.zeros(8,bool))[ch]=value
        return self.update(i)
    def setGain(self,i,g):
        self.state[i]["gain"]=g
        return self.update(i)
    def update(self,i):
        s=self.state[i]
        v=s["route"]*s["gain"]*(not s["paused"])
        if "mute" in s: v[s["mute"]]=0
        for (j,c),d in self.ducks.items():
            if i==j: v[c]*=d["value"]
        return self.cmd("setRoute",i,*v)
    def stop(self,i):
        self.state.pop(i,None)
        self.cmd("drop",i)
    def pause(self,i):
        self.state[i]["paused"]=True
        self.update(i)
    def resume(self,i):
        if not self.playAt(i,self.getPosition(i)): raise ValueError("seek")
        self.state[i]["paused"]=False
        self.update(i)
    def setDucking(self,i,ch,triggers,mode="DUCK"):
        self.ducks[i,ch]=dict(ids=triggers,depth={"OFF":1.,"DUCK":.1,"MUTE":0.}[mode],hold=0,value=1.)
    def render(self):
        for (i,c),d in self.ducks.items():
            if i not in self.state: continue
            v=d["value"]
            if any(self.active(j) for j in d["ids"]):
                d["hold"]=30
                d["value"]=max(d["depth"],v-(1-d["depth"])/20)
            elif d["hold"]: d["hold"]-=1
            else: d["value"]=min(1.,v+(1-d["depth"])/150)
            if d["value"]!=v: self.update(i)
        y=self.cmd("render",pcm=True)
        self.received=time.monotonic_ns()
        self.levels=np.max(np.abs(y),axis=0)
        for s in self.state.values():
            if not s["paused"]: s["pos"]=min(s["pos"]+480,s["length"])
        self.frame+=480
        return y
    def read(self,n): return np.vstack([self.render() for _ in range(n)])
    def getPosition(self,i): return self.state[i]["pos"]
    def getLevels(self): return self.levels
    def getState(self): return self.state
    def __enter__(self): return self
    def __exit__(self,*a): self.close()
