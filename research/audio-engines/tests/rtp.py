"""Read a filtered Ethernet pcap on stdin. Save only aggregates."""
import sys,statistics,json,math
sys.path.insert(0,"tests")
from wire import packets
prev=None
intervals=[]
seq=ts=ssrc=0
payload=bytearray()
for t,_,port,p in packets("/dev/stdin"):
    if port!=5004:continue
    assert len(p)==1164 and p[1]&127==98
    a=int.from_bytes(p[2:4],"big")
    b=int.from_bytes(p[4:8],"big")
    if prev:
        seq+=(a-prev[0])%65536!=1
        ts+=(b-prev[1])%2**32!=48
        ssrc+=p[8:12]!=prev[2]
        intervals.append(round(1e6*(t-prev[3])))
    prev=a,b,p[8:12],t
    if len(payload)<1152000:payload.extend(p[12:])
assert len(intervals)>1000
result=dict(packets=len(intervals)+1,seq_errors=seq,ts_errors=ts,ssrc_changes=ssrc,
    interval_us=[min(intervals),statistics.median(intervals),statistics.quantiles(intervals,n=100)[98],max(intervals)],channels=[])
for i in range(8):
    y=[int.from_bytes(payload[k:k+3],"big",signed=True) for k in range(3*i,len(payload),24)]
    result["channels"].append([sum(x<=0<z for x,z in zip(y,y[1:])),round(20*math.log10(max(map(abs,y))/8388607),2) if any(y) else None])
print(json.dumps(result))
