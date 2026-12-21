import numpy as np, subprocess as sp, csv, re, sqlite3, shutil, json, sys
from pathlib import Path
base=Path("results")
base.mkdir(exist_ok=True)
def dec(m,p,*a):
    return sp.run(["release/decode",m,str(p),*map(str,a)],capture_output=True,timeout=300)
inputs=Path("inputs")
db=sqlite3.connect("inputs/measures.sqlite")
db.execute("create table if not exists measurements (file text primary key, lufs real, tp real, offset_db real)")
paths=sorted(inputs.glob("*.*"))
with (base/"files.csv").open("w") as f,(base/"seek.csv").open("w") as g,(base/"independent.csv").open("w") as h:
    f.write("file,mode,declared,frames,rms,sample,I,M,S,LRA,true_peak,wall_s,cpu_s,rss_kib\n")
    g.write("file,attempts,errors,seconds\n")
    h.write("file,ffmpeg_I,ffmpeg_TP_db,offset_db\n")
    for p in paths:
        if p.suffix==".sqlite" or p.stem in ("bad","disposable"):continue
        if p.name in ["ref.wav","ref.flac","ref.aac","ref.ogg","ref.mp3","ref.m4a","ref.opus","long.flac","random.wav","44100.wav","96000.wav"]:
            r=dec("seek",p,1000 if p.stem in ("random","long") else 30)
            g.write(r.stdout.decode() if not r.returncode else f"{p},0,-1,0\n")
        modes=["plain","ebu","lsp","inf"] if p.stem not in ("musicHour","long") else ["plain","ebu","inf"]
        for m in modes:
            r=dec(m,p)
            r.check_returncode()
            f.write(r.stdout.decode());f.flush()
            if m=="ebu":
                v=r.stdout.decode().split(",")
                i,tp=float(v[6]),float(v[10])
                offset=min(9,-23-i,-2-20*np.log10(tp)) if np.isfinite(i) and tp>0 else 0
                db.execute("insert or replace into measurements values(?,?,?,?)",(p.name,i,tp,float(offset)))
                db.commit()
        cmd=["ffmpeg","-hide_banner","-nostats","-i",str(p),"-af",
             ("pan=mono|c0=0.5*c0+0.5*c1," if p.stem in ("stereo","44100","96000") else "")+
             "aresample=48000,ebur128=peak=true:framelog=verbose","-f","null","-"]
        tail=sp.run(cmd,check=True,capture_output=True,timeout=400).stderr.decode().split("Summary:")[-1]
        h.write(f"{p},"+re.search(r"I:\s+(\S+)",tail)[1]+","+re.search(r"Peak:\s+(\S+)",tail)[1]+f",{offset:.4f}\n")
    for m in ["unlink","truncate","eio"]:
        dest=inputs/"disposable.wav"
        shutil.copyfile(inputs/"random.wav",dest)
        r=dec(m,dest)
        if r.returncode: f.write(f"{dest},{m},384000,error,,,,,,,,,,\n")
        else:f.write(r.stdout.decode())
        dest.unlink(missing_ok=True)
db.close()
stats={"bad_open_code":dec("plain",inputs/"bad.wav").returncode}
for p in ["stereo","44100","96000"]:
    x=np.frombuffer(dec("raw",inputs/(p+".wav")).stdout,"<f4")
    t=np.arange(x.size)/48000
    stats[p]=[round(2*abs(np.mean(x*np.exp(2j*np.pi*t*f))),6) for f in [400,1500]]
(base/"decoder.json").write_text(json.dumps(stats,indent=2)+"\n")
