"""Offline parser regression test. Never opens a network socket."""
import socket
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
n=int(os.getenv('CHANNELS','4'))
assert n in (4,8)
group='239.69.42.18' if n==8 else '239.69.42.10'
os.environ.update(GROUP=group,AUDIO_CHANNELS=str(n))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'experiments/eight/src'))
import tones


def fixture(path, fault):
    with open(path,'wb') as f:
        f.write(struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,65535,1))
        def packet(i, dst, port, data):
            ip=bytearray(20)
            ip[0]=69
            ip[9]=17
            ip[16:]=socket.inet_aton(dst)
            frame=bytes(12)+b'\x08\x00'+ip+struct.pack('!4H',5004,port,len(data)+8,0)+data
            f.write(struct.pack('<IIII',i//1000,i%1000*1000,len(frame),len(frame))+frame)
        packet(0,'239.255.255.255',9875,bytes(8)+f's=Audio AES67-PLAYER\nc=IN IP4 {group}/1\nm=audio 5004 RTP/AVP 98\na=rtpmap:98 L24/48000/{n}\na=ptime:1\na=mediaclk:direct=0\na=clock-domain:PTPv2 0\na=ts-refclk:ptp=IEEE1588-2008:00-11-22-33-44-55-66-77:0\n'.encode())
        g=[10**(-1.5)]*n
        raw=tones.render(g,g)
        if fault!='endian':
            raw=b''.join(raw[i:i+3][::-1] for i in range(0,len(raw),3))
        for i in range(1000):
            seq=65530+i+(fault=='gap' and i>=20)
            stamp=2**32-96+i*(49 if fault=='step' else 48)
            header=struct.pack('!BBHII',128,98,seq%65536,stamp%2**32,12)
            packet(i,group,5004,header+raw[i%10*144*n:(i%10+1)*144*n])


with tempfile.TemporaryDirectory() as tmp:
    for fault in ('none','gap','step','endian'):
        path=Path(tmp)/'fixture.pcap'
        fixture(path,fault)
        r=subprocess.run([sys.executable,str(Path(__file__).with_name('wire.py')),'tones',str(path)],capture_output=True)
        assert (r.returncode==0)==(fault=='none'),r.stdout
        print('PASS fixture',fault)
