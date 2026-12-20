"""Summarize tcpdump's live Ethernet capture without storing payloads."""
from wire import packets,group as target,rtp
import time
import os

before=None
errors=total=0
first=None
count=seq_errors=ts_errors=changes=0
start=time.monotonic()
for t,group,port,p in packets('/dev/stdin'):
    if (group,port)!=(target,rtp):
        continue
    seq=int.from_bytes(p[2:4],'big')
    ts=int.from_bytes(p[4:8],'big')
    ssrc=p[8:12]
    if before:
        last,stamp,source=before
        seq_errors+=(seq-last)%65536!=1
        ts_errors+=(ts-stamp)%2**32!=48
        changes+=ssrc!=source
    if first is None:
        first=t
    last_packet=t
    total+=1
    errors+=bool(seq_errors or ts_errors or changes)
    before=seq,ts,ssrc
    count+=1
    if time.monotonic()-start>=10:
        print(time.strftime('%FT%T'), 'packets',count,'seq_errors',seq_errors,
              'ts_errors',ts_errors,'ssrc_changes',changes,flush=True)
        start=time.monotonic()
        count=seq_errors=ts_errors=changes=0
assert total>=1000 and not errors and abs((total-1)/(last_packet-first)-1000)<3
assert last_packet-first>=int(os.getenv('EXPECT_SECONDS','0'))-2
print('PASS monitor',total)
