"""Timing only. Discard all payloads at capture time except RTP headers."""
import sys, json, statistics
sys.path.insert(0,"tests")
from wire import packets

prev=None
seq=ts=changes=0
delta=[]
for stamp,_,port,p in packets("/dev/stdin"):
    if port!=5004:continue
    assert len(p)>=12 and p[0]==128 and p[1]&127==98
    now=round(stamp*1e6)
    n=int.from_bytes(p[2:4],"big")
    t=int.from_bytes(p[4:8],"big")
    if prev:
        delta.append(now-prev[0])
        seq+=(n-prev[1])%65536!=1
        ts+=(t-prev[2])%4294967296!=48
        changes+=p[8:12]!=prev[3]
    prev=(now,n,t,p[8:12])
q=statistics.quantiles(delta,n=100,method="inclusive")
print(json.dumps(dict(packets=len(delta)+1,seq_errors=seq,timestamp_errors=ts,
    ssrc_changes=changes,interval_us_min_median_p95_p99_max=[
        min(delta),statistics.median(delta),q[94],q[98],max(delta)],
    over_2ms=sum(x>2000 for x in delta),duration_s=sum(delta)/1e6)))
