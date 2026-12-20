"""Bounded capture with independent heartbeats and packet event windows."""
import argparse,collections,datetime,json,os,re,signal,subprocess as sp,threading,time,urllib.request
from pathlib import Path
from inspect_rtp import Track,NORMAL,frames,group,rtp
from logging import Logger
from logging.handlers import RotatingFileHandler

parser=argparse.ArgumentParser()
parser.add_argument('seconds',type=int)
parser.add_argument('directory',type=Path)
parser.add_argument('--receiver',action='store_true')
parser.add_argument('--container',default='a67bench-audio-1')
args=parser.parse_args()
out=args.directory.resolve()
out.mkdir(parents=True,exist_ok=True)
events=Logger('events')
events.addHandler(RotatingFileHandler(out/'events.jsonl',maxBytes=2000000,backupCount=3))
nic='rx0' if args.receiver else os.environ['AUDIO_IF']
prefix=['ip','netns','exec','a67rx'] if args.receiver else []
track=Track()
lock=threading.Lock()
received=active=changes=0
first=last=None
pcap=prefix+['tcpdump','-pni',nic,'-Z','root','-s0','-U']
rule=f'udp dst port {rtp} and dst host {group}'
err=open(out/'tcpdump.log','w')
capture=sp.Popen(pcap+['--immediate-mode','-w','-',rule],stdout=sp.PIPE,stderr=err)
ring=sp.Popen(pcap+['-C','3','-W','4','-w',str(out/'ring.pcap'),rule],stderr=sp.DEVNULL)


def read():
    global received,active,changes,first,last
    post=0
    cycle=collections.deque(maxlen=10)
    for t,tag,p in frames(capture.stdout):
        payload=p[22+(p[14]&15)*4:]
        with lock:
            if len(payload)!=588:
                track.total['Malformed']+=1
                continue
            kinds=track.add(t,payload)
            if not received:
                first=t
            received+=1
            last=t
            active+=payload[12:]!=bytes(576)
            if len(cycle)==10:
                changes+=cycle[0]!=payload[12:]
            cycle.append(payload[12:])
            if (set(kinds)-NORMAL) and not post:
                events.info(json.dumps(list(track.history)))
                post=16
            elif post:
                events.info(json.dumps([track.history[-1]]))
                post-=1


def run(*cmd):
    try:
        return sp.check_output(cmd,text=True,timeout=2,stderr=sp.DEVNULL).strip()
    except Exception:
        return None


def file(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def poll():
    try:
        with urllib.request.urlopen('http://127.0.0.1:18067/api/ptp/status',timeout=.4) as f:
            ptp=json.load(f)
    except Exception:
        ptp={}
    base='/proc/asound/RAVENNA/pcm0p/sub0/'
    return dict(ptp=ptp,alsa=file(base+'status'),params=file(base+'hw_params'),
        containers=run('docker','ps','-a','--format','{{.Names}} {{.Status}}'),
        links=run(*prefix,'ip','-s','-j','link','show','dev',nic),
        cpu=file('/proc/stat').splitlines()[0],ram=file('/proc/meminfo').splitlines()[2],
        pcpu=run('ps','-C','aes67-daemon,python3','-o','comm,pcpu,rss'))


stop=threading.Event()
for sig in (signal.SIGINT,signal.SIGTERM):
    signal.signal(sig,lambda *_:stop.set())
thread=threading.Thread(target=read,daemon=True)
thread.start()
before=time.monotonic()
until=before+args.seconds
since=time.time()
old=collections.Counter()
with (out/'metrics.jsonl').open('x',buffering=1) as log:
    if os.geteuid()==0 and os.getenv("SUDO_UID"):
        os.fchown(log.fileno(),int(os.environ["SUDO_UID"]),-1)
    try:
        while not stop.is_set() and before<until:
            stop.wait(min(10 if args.seconds>=3600 else 1,until-before))
            data=poll()
            now=time.time()
            # docker logs delivers stderr on a separate channel.
            try:
                logs=sp.check_output(['docker','logs','--tail','100','--since',str(since),'--until',str(now),args.container],stderr=sp.STDOUT,text=True,timeout=2)
                # A full tail may omit messages within the requested interval.
                if len(logs.splitlines())>=100:
                    logs=None
            except Exception:
                logs=None
            since=now
            with lock:
                current=time.monotonic()
                data.update(t=now,elapsed=current-before,packets=received,active=active,pcm10_diff=changes,
                            rate=(received-1)/(last-first) if received>1 and last>first else 0,
                            wall_rate=received/(current-before),last=last,ssrc=track.last[3] if track.last else None,
                            peak_ms=track.peak,counts=dict(track.total-old),reader=thread.is_alive(),ring=ring.poll() is None,
                            xruns=len(re.findall(r'underrun|XRUN',logs,re.I)) if logs is not None else None)
                before=current
                old=track.total.copy()
                received=active=changes=0
                track.peak=0.
            log.write(json.dumps(data)+'\n')
    finally:
        for proc in (capture,ring):
            proc.send_signal(signal.SIGINT)
        for proc in (capture,ring):
            proc.wait(timeout=4)
        thread.join(timeout=3)
        err.close()
        track.finish()
        drops=re.search(r'(\d+) packets dropped by kernel',file(out/'tcpdump.log') or '')
        if drops:
            track.capture_drops(int(drops[1]))
        else:
            track.total['MissingCaptureStats']+=1
        if before<until:
            track.total['Incomplete']+=1
        with (out/'summary.json').open('x') as summary:
            json.dump(dict(track.total),summary)
            if os.geteuid()==0 and os.getenv("SUDO_UID"):
                os.fchown(summary.fileno(),int(os.environ["SUDO_UID"]),-1)
