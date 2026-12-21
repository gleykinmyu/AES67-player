"""Paced file-only engine with independent Unix datagram clients."""
from run import *
import socket, tempfile, shutil
def continuous(name,seconds,directory):
    address=directory+"/control"
    log=Path(directory)/"latest.json"
    stop=False
    def shutdown(*args):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGTERM,shutdown)
    with Engine(name,8) as e,socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as s:
        s.bind(address)
        s.setblocking(False)
        for i in range(8):
            assert e.playMusic(i,path(i),unit[i])
        expected=np.stack([tone(i,480) for i in range(8)],axis=1)
        e.read(2)
        a=snapshot(e.p.pid)
        begin=time.monotonic()
        missed=errors=commands=0
        worst=0.
        rss=a["VmRSS"]
        gain=1.
        for k in range(seconds*100):
            if stop: break
            if k and (k+2)%500==0:
                for i in range(8):
                    if not e.playAt(i,0):
                        e.stop(i)
                        e.playMusic(i,path(i),unit[i])
                        if i==0:e.setGain(i,gain)
            reply=None
            try:
                data,reply=s.recvfrom(128)
                if data in [b"half",b"full"]:
                    gain=.5 if data==b"half" else 1.
                    e.setGain(0,gain)
                if data==b"stop":stop=True
                commands+=1
            except BlockingIOError:pass
            y=e.render()
            err=peak(y[:,1:]-expected[:,1:])
            if name=="base" and (k+2)%500 in [499,0]:
                ramp=.5-.5*np.cos(np.linspace(0,np.pi,480))
                if (k+2)%500==499:ramp=ramp[::-1]
                err=peak(y[:,1:]-expected[:,1:]*ramp[:,None])
            if err>.0001:errors+=1
            if reply:
                try:s.sendto(json.dumps([k,peak(y[:,0]),errors]).encode(),reply)
                except OSError:pass
            left=begin+(k+1)*.01-time.monotonic()
            missed+=left<0
            worst=max(worst,-left)
            if left>0:time.sleep(left)
            if k%500==0 or k+1==seconds*100 or stop:
                if shutil.disk_usage(directory).free<64*1024**2:raise OSError("space")
                b=snapshot(e.p.pid)
                rss=max(rss,b["VmRSS"])
                elapsed=time.monotonic()-begin
                state=dict(blocks=k+1,errors=errors,commands=commands,late=missed,worst_ms=1000*worst,max_rss=rss,
                           **performance(a,b,elapsed,elapsed))
                tmp=log.with_suffix(".tmp")
                tmp.write_text(json.dumps(state))
                tmp.replace(log)
        s.close()
        Path(address).unlink(missing_ok=True)
def client(directory,op):
    with socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as s:
        s.settimeout(2)
        s.bind("\0a67-test-"+str(os.getpid()))
        s.sendto(op.encode(),directory+"/control")
        if op!="disconnect":print(s.recv(256).decode())
def check(name):
    with tempfile.TemporaryDirectory() as d:
        proc=sp.Popen(["python3",__file__,"serve",name,"6",d])
        try:
            for _ in range(500):
                if (Path(d)/"control").exists():break
                time.sleep(.01)
            observations=[]
            for cmd in ("full","disconnect","half","status","full"):
                a=sp.check_output(["python3",__file__,"client",d,cmd],timeout=4)
                if a: observations.append(json.loads(a))
            assert proc.wait(12)==0
            state=json.loads((Path(d)/"latest.json").read_text())
            a,b,c,f=observations
            ok=state["errors"]==0 and a[0]<b[0]<c[0]<f[0] and abs(c[1]-.0625)<.001 and abs(f[1]-.125)<.001
            save("control-"+name,dict(status="PASS" if ok else "FAIL",observations=observations,**state))
        finally:
            if proc.poll() is None:proc.terminate();proc.wait()
if __name__=="__main__":
    op,*args=sys.argv[1:]
    if op=="serve":continuous(args[0],int(args[1]),args[2])
    elif op=="client":client(*args)
    elif op=="check":
        for name in args:check(name)
