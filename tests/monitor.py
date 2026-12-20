"""Summarize tcpdump's live Ethernet capture without storing payloads."""
from wire import packets
import time,os
expected=os.getenv('GROUP','239.69.42.10')

before=None
count=seq_errors=ts_errors=changes=0
start=time.monotonic()
for t,group,port,p in packets('/dev/stdin'):
    if (group,port)!=(expected,5004):
        continue
    seq=int.from_bytes(p[2:4],'big')
    ts=int.from_bytes(p[4:8],'big')
    ssrc=p[8:12]
    if before:
        last,stamp,source=before
        seq_errors+=(seq-last)%65536!=1
        ts_errors+=(ts-stamp)%2**32!=48
        changes+=ssrc!=source
    before=seq,ts,ssrc
    count+=1
    if time.monotonic()-start>=10:
        print(time.strftime('%FT%T'), 'packets',count,'seq_errors',seq_errors,
              'ts_errors',ts_errors,'ssrc_changes',changes,flush=True)
        start=time.monotonic()
        count=seq_errors=ts_errors=changes=0
