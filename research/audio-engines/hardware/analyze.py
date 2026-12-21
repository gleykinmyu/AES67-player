"""Validate isolated 48 kHz L24 test packets. Never print source IDs or addresses."""
import json
import struct
import sys
import numpy as np

def packets(f):
    magic=f.read(24)
    endian={b"\xd4\xc3\xb2\xa1":"<",b"\xa1\xb2\xc3\xd4":">"}[magic[:4]]
    assert struct.unpack(endian+"I",magic[20:])[0]==1
    while head:=f.read(16):
        sec,usec,size,orig=struct.unpack(endian+"IIII",head)
        assert size==orig and 1206<=size<=1518
        p=f.read(size)
        assert p[12:14]==b"\x08\0" and p[23]==17
        udp=14+4*(p[14]&15)
        assert int.from_bytes(p[udp+2:udp+4],"big")==5004
        r=p[udp+8:]
        assert len(r)==1164 and r[0]==128 and (r[1]&127)==98
        yield sec*1000000+usec,*struct.unpack("!HII",r[2:12]),r[12:]

def pattern(phase):
    freq=400+100*np.arange(16)
    single=10**(-30/20)*np.sin(np.arange(480)[:,None]*freq*2*np.pi/48000)
    return [single[:,:8],np.repeat(single[:,0:1],8,axis=1),(single[:,:8]+single[:,8:])/2][phase]

def decode(raw):
    p=np.frombuffer(raw,dtype=np.uint8).reshape(-1,8,3)
    signed=p[:,:,0].astype(np.int32)<<24 | p[:,:,1].astype(np.int32)<<16 | p[:,:,2].astype(np.int32)<<8
    return signed.astype(np.float32)/np.float32(2147483648)

def audio(raw):
    # Locate the first fade, then lock one origin for all six sections.
    probe=decode(raw[:6000*1152])
    idx=np.flatnonzero(abs(probe[:,0])>.005)
    assert len(idx)>0,"first tone not found"
    edge=int(idx[0])
    ref=pattern(0)
    lo=max(0,edge-480)
    candidate=abs(probe[lo+480:edge+481,0])
    origins=np.flatnonzero(candidate<.0001)+lo
    start=int(min(origins,key=lambda x:np.max(abs(probe[x+480:x+960]-ref))))
    nframes=len(raw)//24
    sections=[]
    quiet=0.
    last=0
    for k in range(6):
        offset=start+k*480000
        end=offset+384000
        assert end<=nframes,"truncated trial"
        quiet=max(quiet,float(abs(decode(raw[last*24:offset*24])).max(initial=0)))
        y=decode(raw[offset*24:end*24]).reshape(800,480,8)
        expected=pattern(k%3)
        ramp=(.5-.5*np.cos(np.linspace(0,np.pi,480)))[:,None]
        error=abs(y[1:-1]-expected).max(axis=(1,2))
        fades=max(abs(y[0]-expected*ramp).max(),abs(y[-1]-expected*ramp[::-1]).max())
        spectrum=np.abs(np.fft.rfft(y[100],axis=0))*2/480
        bins=[(np.flatnonzero(x>.001)*100).tolist() for x in spectrum.T]
        sections.append(dict(phase=k%3,frequencies_hz=bins,
            max_error=float(error.max()),bad_blocks=int((error>.00002).sum()),
            max_fade_error=float(fades),peak_dbfs=round(float(20*np.log10(abs(y).max())),4)))
        last=end
    quiet=max(quiet,float(abs(decode(raw[last*24:])).max(initial=0)))
    return dict(silence_peak=quiet,first_frame=start,trailing_frames=nframes-last,sections=sections,
        pcm_ok=bool(quiet==0 and start>=48000 and nframes-last>=4800 and
                    all(s["bad_blocks"]==0 and s["max_fade_error"]<.00002 for s in sections)))

def measure(stream):
    raw=bytearray()
    intervals=[]
    seq=ts=ssrc=0
    prev=None
    for t,a,b,c,x in stream:
        if prev:
            intervals.append(t-prev[0])
            seq+=(a-prev[1])%65536!=1
            ts+=(b-prev[2])%4294967296!=48
            ssrc+=c!=prev[3]
        prev=t,a,b,c
        raw.extend(x)
    d=np.asarray(intervals)
    r=dict(packets=len(d)+1,seq_errors=seq,timestamp_errors=ts,ssrc_changes=ssrc,
        interval_us_min_median_p95_p99_max=np.percentile(d,[0,50,95,99,100]).tolist(),
        over_2ms=int((d>2000).sum()),duration_s=float(d.sum()/1e6))
    try:
        r.update(audio(memoryview(raw)))
    except (ValueError,AssertionError) as exc:
        r.update(pcm_ok=False,error=str(exc))
    r["status"]="PASS" if r["packets"]==62000 and seq+ts+ssrc==0 and r["pcm_ok"] else "FAIL"
    return r

if __name__=="__main__":
    with open(sys.argv[1],"rb") as f:
        r=measure(packets(f))
    print(json.dumps(r,indent=1))
    sys.exit(r["status"]!="PASS")
