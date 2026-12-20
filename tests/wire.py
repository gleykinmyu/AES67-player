import os
channels=int(os.getenv('CHANNELS','4'))
group=os.getenv('GROUP','239.69.42.10')
import struct
import sys
import socket
from audio import measure


def packets(path):
    with open(path,'rb') as f:
        header=f.read(24)
        endian={b'\xd4\xc3\xb2\xa1':'<',b'\xa1\xb2\xc3\xd4':'>'}[header[:4]]
        assert struct.unpack(endian+'I',header[20:])[0]==1
        while True:
            rec=f.read(16)
            if not rec:
                return
            sec,usec,size,_=struct.unpack(endian+'IIII',rec)
            pkt=f.read(size)
            if pkt[12:14]!=b'\x08\x00' or pkt[23]!=17:
                continue
            ip=pkt[14:]
            udp=ip[(ip[0]&15)*4:]
            _,port,length,_=struct.unpack('!4H',udp[:8])
            yield sec+usec/1e6,socket.inet_ntoa(ip[16:20]),port,udp[8:length]


if __name__=='__main__':
    mode=sys.argv[1]
    count=0
    audio=bytearray()
    sap=False
    for t,dst,port,p in packets(sys.argv[2]):
        if port==9875 and group.encode()+b'/' in p:
            print(p[8:].decode(errors='replace'))
            sap=all(x in p for x in (f'L24/48000/{channels}'.encode(), b'a=ptime:1\n',group.encode()+b'/',b'm=audio 5004 RTP/AVP 98',b'IEEE1588-2008:',b'a=mediaclk:direct=0',b'PTPv2 0'))
        if (dst,port)!=(group,5004):
            continue
        v,pt,s,ts,ssrc=struct.unpack('!BBHII',p[:12])
        assert v==128 and pt&127==98 and len(p)==12+144*channels
        if count:
            assert (s-prev)%65536==1 and (ts-last)%2**32==48 and ssrc==source,(count,s,prev,ts,last)
        else:
            start=t
            source=ssrc
        prev,last,end=s,ts,t
        count+=1
        if count<=1000:
            audio.extend(p[12:])
        if mode=='silence':
            assert not any(p[12:])
    print('RTP packets',count,'SDP',sap)
    assert count>=1000
    rate=(count-1)/(end-start)
    print('packets/s',rate)
    assert abs(rate-1000)<3
    if mode=='tones':
        measure(audio,'big',channels=channels)
    assert sap
    print('PASS RTP/SDP')
