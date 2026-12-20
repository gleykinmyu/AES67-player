"""Inspect the switch trunk independently from receiver packet loss."""
from pathlib import Path
import os
import socket
import sys
from wire import frames,group,rtp


def check(root,e):
    expected=None if e['MODE']=='baseline' else int(e['AUDIO_VLAN_ID'])
    for port in ('ctrl0','trunk'):
        seen=set()
        for _,vid,p in frames(Path(root)/(port+'.pcap')):
            if port=='trunk':
                assert vid==expected or (e['CONTROL_IF'] and vid==int(e['CONTROL_VLAN_ID']))
            if p[12:14]!=b'\x08\x00' or p[23]!=17:
                continue
            dst=socket.inet_ntoa(p[30:34])
            offset=14+(p[14]&15)*4
            dport=int.from_bytes(p[offset+2:offset+4],'big')
            if (dst,dport) in {(group,rtp),('239.255.255.255',9875),('224.0.1.129',319),('224.0.1.129',320)}:
                assert port=='trunk' and vid==expected,(port,dst,dport,vid)
                seen.add((dst,dport))
        if port=='trunk':
            assert len(seen)==4,seen
    print('PASS audio VLAN and isolation of RTP, SAP and PTP')


if __name__=='__main__':
    check(sys.argv[1],os.environ)
