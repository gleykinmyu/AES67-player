"""Site-specific, bounded test. Run under a system unit with ExecStopPost recovery."""
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess as sp
import sys
import time
import urllib.request

here = Path(__file__).resolve().parent
run = here.parent
saved = run / "resume.json"
gate = run / "go"
dump = run / "tx.pcap"
probe = run.name + "-probe"
daemon = run.name + "-daemon"
alsa = Path("/proc/asound/card2/pcm0p/sub0")
os.umask(0o077)

def require(cond, message):
    if not cond:
        raise RuntimeError(message)

def command(*args, timeout=15):
    return sp.check_output(args, text=True, timeout=timeout).strip()

def api(name):
    with urllib.request.urlopen("http://127.0.0.1:18067/api/"+name,timeout=1) as f:
        return json.load(f)

def player(op="status", **kwargs):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(2)
        s.connect("state/control/player.sock")
        s.sendall(json.dumps(dict(op=op, **kwargs)).encode()+b"\n")
        return json.loads(s.makefile().readline())

def ready():
    data = player()
    require(data.get("ready") and data["tones"]==[None]*8, "player not ready")
    channels = data["channels"]
    require(len(channels)==8 and all(c["file"]==0 for c in channels[1:]), "busy channel")
    return channels[0]

def current(c):
    return {k:c[k] for k in ("track","db","loop","duration")}

def wait_for(fn, seconds, desc):
    deadline = time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            if fn(): return
        except (OSError, ValueError, KeyError, RuntimeError):
            pass
        time.sleep(.25)
    raise TimeoutError(desc)

def audio_ok():
    if api("ptp/status")["status"]!="locked":return False
    if "RUNNING" not in (alsa/"status").read_text():return False
    hw = dict(x.split(": ",1) for x in (alsa/"hw_params").read_text().splitlines() if ": " in x)
    src, = api("sources")["sources"]
    return (src==config and all(hw.get(k)==v for k,v in {
        "format":"S24_3LE","access":"MMAP_INTERLEAVED","channels":"8","rate":"48000 (48000/1)",
        "period_size":"48","buffer_size":"1920"}.items()))

def preflight():
    require(config["enabled"] and config["map"]==list(range(8)) and config["codec"]=="L24","profile")
    require(ipaddress.ip_address(config["address"]).is_multicast,"multicast")
    require(audio_ok(),"PTP, source or ALSA mismatch")
    c = ready()
    require(c["file"]==4 and c["loop"] and c["track"] and c["duration"]>10,"expected looping music")
    cid = command("docker","compose","ps","-q","audio")
    require(len(cid)==64,"audio ID")
    require(command("docker","inspect","-f","{{.Image}}",cid)==command("docker","image","inspect","-f","{{.Id}}","local/aes67:28ad64f"),"image")
    require(not any(p.exists() for p in [gate,dump,saved]),"use a fresh directory")
    require(run.name.startswith("a67-ma.") and os.access(run/"probe",os.X_OK),"probe")
    require(not command("docker","ps","-aq","--filter","name="+run.name),"duplicate run")
    command("sudo","-n","/usr/bin/tcpdump","-d","udp and dst port 5004")
    command("docker","image","inspect","-f","{{.Id}}","a67-bench:uwzc")
    print("preflight OK; loop remaining",round(c["duration"]-c["pos"],2),flush=True)
    return cid,current(c)

def restore():
    if not saved.exists(): return
    data=json.loads(saved.read_text())
    cid=data["cid"]
    for name in (probe,daemon):
        if command("docker","ps","-q","--filter","name=^/"+name+"$"):
            sp.run(["docker","stop","-t","4",name],timeout=12,check=False)
    if command("docker","inspect","-f","{{.State.Running}}",cid)!="true":
        command("docker","start",cid)
    wait_for(lambda:audio_ok() and ready() is not None,100,"original readiness")
    c=ready()
    if c["file"]==0:
        player("music",channel=1,track=data["track"],db=data["db"],loop=data["loop"])
    def matches():
        ch=ready()
        return ch["file"]==4 and current(ch)=={k:data[k] for k in current(ch)}
    wait_for(matches,8,"resume")
    t=ready()["pos"]
    time.sleep(1)
    require(audio_ok() and matches() and ready()["pos"]!=t,"not advancing")
    saved.unlink()
    print("RESTORED original container, source, ALSA, PTP, track, gain, loop, tones and playback",flush=True)

def perform(work):
    cid,original=preflight()
    require((work/"15.wav").is_file(),"fixtures")
    start=time.monotonic()
    while True:
        c=ready()
        remaining=c["duration"]-c["pos"]
        require(current(c)==original and time.monotonic()-start<original["duration"]+3,"music changed")
        if remaining<=.15:break
        time.sleep(min(2,max(.01,remaining-.11)))
    require(audio_ok(),"pre-stop check")
    with saved.open("x") as f:json.dump(dict(cid=cid,**original),f)
    print("switching at loop boundary",remaining,flush=True)
    command("docker","stop","-t","6",cid)
    command("docker","compose","run","--rm","-d","--no-deps","--name",daemon,
            "--entrypoint","/bin/bash","-v",str(here)+":/trial:ro","audio","/trial/daemon.sh")
    wait_for(lambda:api("sources")["sources"]==[config],18,"daemon")
    with (run/"writer.log").open("x") as log:
        proc=sp.Popen(["docker","run","--rm","--name",probe,"--network","none","--cap-drop","ALL",
            "--user","1000:1000","--group-add",str(os.stat("/dev/snd/pcmC2D0p").st_gid),
            "--device","/dev/snd/controlC2","--device","/dev/snd/pcmC2D0p",
            "-v",str(run)+":/trial:ro","-v",str(work)+":/trial/work:ro","-w","/trial",
            "a67-bench:uwzc","timeout","115","./probe","--approved"],stdout=log,stderr=sp.STDOUT)
        wait_for(audio_ok,38,"trial readiness")
        require(proc.poll() is None,"probe failed")
        with dump.open("xb") as stream, (run/"capture.log").open("x") as err:
            cap=sp.Popen(["sudo","-n","/usr/bin/timeout","-s","INT","68","/usr/bin/tcpdump",
                "-U","-B","4096","-p","-Q","out","-ni","eth0.10","-s","0","-c","62000","-w","-",
                "udp and dst host "+config["address"]+" and dst port 5004"],stdout=stream,stderr=err)
            wait_for(lambda:dump.stat().st_size>1250000,4,"no capture")
            require(audio_ok(),"not locked")
            gate.touch(exist_ok=False)
            print("gate open; PTP locked, 8 x 48k S24_3LE 48/1920",flush=True)
            checks=0
            while proc.poll() is None:
                require(audio_ok(),"clock or source changed")
                checks+=1
                time.sleep(.5)
            print("PTP and ALSA samples",checks,flush=True)
            require(proc.returncode==0,"writer failed")
            require(cap.wait(8)==0,"incomplete capture")

if __name__=="__main__":
    config,=json.loads(Path("experiments/eight/config/status8.json").read_text())["sources"]
    if sys.argv[1:]==["restore"]:restore()
    elif len(sys.argv)==3 and sys.argv[1]=="--approved":
        try:perform(Path(sys.argv[2]).resolve())
        finally:restore()
    else:preflight()
