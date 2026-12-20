"""Estimate sample age at a sender capture using a single two-step PTP master."""
import argparse
import bisect
import json
import socket
import statistics
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from wire import frames,group,rtp


def estimate(t,ts,ref):
    i=bisect.bisect_left(ref,(t,))
    if not 0<i<len(ref):
        return None
    (a,x),(b,y)=ref[i-1:i+1]
    if not 0<b-a<=.5 or not 0<y-x<=500000000:
        return None
    ns=x+round((t-a)/(b-a)*(y-x))
    # Nearest signed difference across 32-bit RTP wrap, in milliseconds.
    return ((ns*48000-ts*10**9+2**31*10**9)%(2**32*10**9)-2**31*10**9)/48e9


def analyze(path,master,domain):
    sync={}
    ref=[]
    packets=[]
    sources=set()
    masters=set()
    for t,_,p in frames(path):
        if len(p)<42 or p[12:14]!=b'\x08\x00' or p[23]!=17:
            continue
        off=14+(p[14]&15)*4
        port=int.from_bytes(p[off+2:off+4],'big')
        q=p[off+8:]
        if port==rtp and p[30:34]==socket.inet_aton(group):
            if len(q)<12 or q[0]!=128 or q[1]&127!=98:
                raise ValueError('expected RTP PT98')
            sources.add(q[8:12])
            packets.append((t,int.from_bytes(q[4:8],'big')))
        elif port in (319,320) and p[26:30]==socket.inet_aton(master) and len(q)>=44 and q[1]&15==2 and q[4]==domain:
            key=q[20:32]
            if q[0]&15==0:
                sync[key]=t
            if q[0]&15==8 and key in sync:
                masters.add(key[:10])
                ref.append((sync.pop(key),int.from_bytes(q[34:40],'big')*10**9+int.from_bytes(q[40:44],'big')))
    if len(masters)!=1 or len(sources)!=1:
        raise ValueError('expected one two-step PTP master and one SSRC')
    ref.sort()
    ages=sorted(v for t,ts in packets if (v:=estimate(t,ts,ref)) is not None)
    if not ages:
        raise ValueError('no overlapping samples')
    return dict(packets=len(packets),pairs=len(ref),usable=len(ages),mean_ms=statistics.mean(ages),
                median_ms=statistics.median(ages),p99_ms=ages[int(.99*(len(ages)-1))],
                max_ms=max(ages),over_2ms=sum(x>2 for x in ages))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('capture')
    parser.add_argument('master')
    parser.add_argument('--domain',type=int,default=0)
    args=parser.parse_args()
    print(json.dumps(analyze(args.capture,args.master,args.domain),indent=2))
