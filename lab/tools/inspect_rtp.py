"""Report capture facts, separating arrival timing from media and clock continuity."""
from collections import Counter
import json,sys,struct,statistics,os
from pathlib import Path
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'tests'),str(Path(__file__).resolve().parents[1]/'tests/timestamp')]
from wire import frames,group,rtp
from classify import Track,NORMAL
import socket


def observe(file,events=None):
    track=Track()
    tags=Counter()
    counts=Counter()
    intervals=[]
    examples=[]
    cycle={}
    first_audio=None
    prev=None
    n=errors=active=0
    sources=set()
    post=0
    for t,tag,p in frames(file):
        if p[12:14]!=b'\x08\x00' or p[23]!=17:
            continue
        udp=14+(p[14]&15)*4
        dst=socket.inet_ntoa(p[30:34])
        port=int.from_bytes(p[udp+2:udp+4],'big')
        if (dst,port)!=(group,rtp):
            if port in (319,320,9875):
                counts[port]+=1
            continue
        tags[str(tag)]+=1
        data=p[udp+8:]
        if len(data)!=588:
            errors+=1
            continue
        seq,stamp,ssrc=struct.unpack('!HII',data[2:12])
        sources.add(ssrc)
        kinds=track.add(t,data)
        if n==0:
            start=t
        else:
            intervals.append((t-end)*1e3)
            if set(kinds)-NORMAL:
                if len(examples)<4:
                    examples.append([seq,(seq-prev[0])%65536,(stamp-prev[1])%2**32,kinds])
                if events and not post:
                    events.write(json.dumps(list(track.history))+'\n')
                    post=16
            elif post:
                events.write(json.dumps(track.history[-1])+'\n')
                post-=1
        prev=seq,stamp
        end=t
        n+=1
        if data[12:]!=bytes(576):
            active+=1
            first_audio=first_audio or t
        if n-10 in cycle and cycle[n-10]!=data[12:]:
            counts['pcm10_diff']+=1
        cycle[n]=data[12:]
        cycle.pop(n-10,None)
    track.finish()
    return dict(first_audio=first_audio,packets=n,active=active,malformed=errors,other=dict(counts),vid=dict(tags),ssrc=sorted(sources),
                rate=round((n-1)/(end-start),3) if n>1 and end>start else None,
                peak_jitter_ms=round(track.peak,4),max_gap_ms=round(max(intervals,default=0),4),
                classes=dict(track.total),examples=examples)


if __name__=='__main__':
    for f in sys.argv[1:]:
        print(json.dumps(dict(path=f,**observe(f))))
