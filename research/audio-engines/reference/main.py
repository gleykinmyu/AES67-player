import os, sys, struct, time, math

os.environ["AUDIO_CHANNELS"]="8"
sys.path.insert(0,"../../experiments/eight/src")
import player
voices=[player.Voice() for _ in range(8)]
clips={}
print("ready",flush=True)
for line in sys.stdin:
    op,*args=line.split()
    t=time.monotonic_ns()
    if op=="quit": break
    if op=="render":
        raw=player.mix(voices,[],bytes(480*24))
        sys.stdout.buffer.write(struct.pack("<q",t)+raw)
        sys.stdout.flush()
        continue
    i=int(args[0])
    try:
        if op=="loadFile":
            clips[i]=player.load(args[1])
            result=len(clips[i])
        elif op=="setRoute":
            g=list(map(float,args[1:]))
            if i>=8 or any(g[:i]+g[i+1:]): raise ValueError()
            v=voices[i]
            if g[i]==0: v.pending=()
            elif v.file: v.db=20*math.log10(g[i])
            else: v.pending=(4,20*math.log10(g[i]),"fixture",clips[i],False)
            result=t
        elif op=="drop":
            clips.pop(i,None)
            voices[i]=player.Voice()
            result=1
        else: result=-1
    except Exception:
        result=-1
    print(result,flush=True)
