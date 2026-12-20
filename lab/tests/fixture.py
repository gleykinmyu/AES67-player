"""Offline parser regression test. Never opens a network socket."""
import socket
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from audio import tones


def fixture(path, fault):
    with open(path,'wb') as f:
        f.write(struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,65535,1))
        def packet(i, dst, port, data):
            if fault=='sdp' and port==9875:
                data=data.replace(b'ptime:1',b'ptime:2')
            ip=bytearray(20)
            ip[0]=69
            ip[9]=17
            ip[16:]=socket.inet_aton(dst)
            frame=bytes(12)+b'\x08\x00'+ip+struct.pack('!4H',5004,port,len(data)+8,0)+data
            if fault=='tagged':
                frame=frame[:12]+struct.pack('!HH',0x8100,20)+frame[12:]
            if fault=='jitter' and 100<=i<300:
                i=100
            if fault=='rate':
                i*=2
            f.write(struct.pack('<IIII',i//1000,i%1000*1000,len(frame),len(frame))+frame)
        packet(0,'239.255.255.255',9875,b'\x20'+bytes(7)+b'application/sdp\0s=Audio AES67-PLAYER\nc=IN IP4 239.69.42.10/1\nm=audio 5004 RTP/AVP 98\na=rtpmap:98 L24/48000/4\na=ptime:1\na=mediaclk:direct=0\na=clock-domain:PTPv2 0\na=ts-refclk:ptp=IEEE1588-2008:00-11-22-33-44-55-66-77:0\n')
        g=[10**(-1.5)]*4
        raw=tones.render(g,g)
        if fault!='endian':
            raw=b''.join(raw[i:i+3][::-1] for i in range(0,len(raw),3))
        for i in range(1100):
            if fault in ('loss','impaired') and i%50==25:
                continue
            seq=65530+i+(fault=='gap' and i>=20)
            stamp=2**32-96+i*(49 if fault=='step' else 48)
            if fault=='duplicate' and i==30:
                seq-=1
                stamp-=48
            if fault=='reorder' and i==40:
                seq-=2
            header=struct.pack('!BBHII',128,98,seq%65536,stamp%2**32,12)
            chunk=raw[i%10*576:(i%10+1)*576]
            if fault=='short':
                chunk=chunk[:-1]
            if fault in ('silence','leak'):
                chunk=bytes(576)
                if fault=='leak' and i==999:
                    chunk=bytes(575)+bytes([1])
            packet(i,'239.69.42.10',5004,header+chunk)


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as tmp:
        for fault in ('none','gap','step','endian','duplicate','rate','reorder','tagged','short','silence','leak','loss','impaired','sdp','jitter'):
            path=Path(tmp)/'fixture.pcap'
            fixture(path,fault)
            r=subprocess.run([sys.executable,str(Path(__file__).with_name('wire.py')),'impaired' if fault=='impaired' else 'silence' if fault in ('silence','leak') else 'tones',str(path)],capture_output=True)
            assert (r.returncode==0)==(fault in ('none','tagged','silence','impaired')),r.stdout
            print('PASS fixture',fault)
            if fault in ('none','tagged','duplicate','loss'):
                with path.open('rb') as stream:
                    monitor=subprocess.run([sys.executable,str(Path(__file__).with_name('monitor.py'))],stdin=stream,capture_output=True,env=dict(os.environ,EXPECT_SECONDS='1'))
                    assert (monitor.returncode==0)==(fault in ('none','tagged')),monitor.stderr
                print('PASS monitor fixture',fault)
