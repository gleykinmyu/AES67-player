"""Classic Ethernet pcap, including VLAN and short monitoring captures."""
import os
from contextlib import nullcontext
import struct
import sys
import socket
from audio import measure

group=os.getenv('MULTICAST_ADDRESS','239.69.42.10')
rtp=int(os.getenv('RTP_PORT','5004'))
domain=os.getenv('PTP_DOMAIN','0')
name=os.getenv('SOURCE_NAME','AES67-PLAYER')


def frames(path):
    with (nullcontext(path) if hasattr(path,'read') else open(path,'rb')) as f:
        header=f.read(24)
        endian={b'\xd4\xc3\xb2\xa1':'<',b'\xa1\xb2\xc3\xd4':'>'}[header[:4]]
        assert struct.unpack(endian+'I',header[20:])[0]==1
        while True:
            rec=f.read(16)
            if not rec:
                return
            sec,usec,size,_=struct.unpack(endian+'IIII',rec)
            assert 14<=size<=65535
            pkt=f.read(size)
            assert len(pkt)==size
            vid=None
            if pkt[12:14]==b'\x81\x00':
                vid=int.from_bytes(pkt[14:16],'big')&4095
                pkt=pkt[:12]+pkt[16:]
            yield sec+usec/1e6,vid,pkt


def packets(path):
    for t,_,pkt in frames(path):
        if pkt[12:14]!=b'\x08\x00' or pkt[23]!=17:
            continue
        ip=pkt[14:]
        udp=ip[(ip[0]&15)*4:]
        _,port,length,_=struct.unpack('!4H',udp[:8])
        yield t,socket.inet_ntoa(ip[16:20]),port,udp[8:length]


def announcement(p):
    assert p[:2]==b'\x20\x00' and p[8:24]==b'application/sdp\0'
    lines=p[24:].decode().splitlines()
    for item in ('a=rtpmap:98 L24/48000/4','a=ptime:1',f'c=IN IP4 {group}/1',
                 f'm=audio {rtp} RTP/AVP 98','a=mediaclk:direct=0',f'a=clock-domain:PTPv2 {domain}'):
        assert item in lines,item
    assert any(x.startswith('a=ts-refclk:ptp=IEEE1588-2008:') and x.endswith(':'+domain) for x in lines)
    assert any(x.startswith('s=') and x.split()[-1].split('=')[-1]==name for x in lines)


def analyze(path,mode):
    from timestamp.classify import Track
    track=Track()
    count=0
    audio=bytearray()
    sap=False
    for t,dst,port,p in packets(path):
        if (dst,port)==('239.255.255.255',9875) and name.encode() in p and p[:1]!=b'\x24':
            announcement(p)
            sap=True
        if (dst,port)!=(group,rtp):
            continue
        track.add(t,p)
        if not count:
            start=t
        end=t
        count+=1
        if count<=1000:
            audio.extend(p[12:])
        if mode=='silence':
            assert not any(p[12:])
    track.finish()
    print('packets',count,'SDP',sap,'counts',dict(track.total),'peak arrival jitter ms',round(track.peak,4))
    lost=track.total['PacketLoss']
    assert count>=1000 and sap
    assert not any(track.total[k] for k in ('Duplicate','Reordered','SSRCChange','StreamRestart',
                   'TimestampForwardJump','TimestampBackwardJump','UnknownDiscontinuity'))
    rate=(count-1+lost)/(end-start)
    print('source packets/s',rate)
    assert abs(rate-1000)<3
    assert track.peak<=float(os.getenv('MAX_JITTER_MS','5')),'jitter limit'
    if mode=='impaired':
        assert 0.005<lost/(lost+count)<0.05
    else:
        assert not lost
        if mode=='tones':
            measure(audio,'big')
        else:
            assert mode=='silence'
    print('PASS RTP/SDP',mode)


if __name__=='__main__':
    analyze(sys.argv[2],sys.argv[1])
