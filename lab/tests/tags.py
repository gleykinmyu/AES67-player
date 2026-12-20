"""Assert bidirectional VLAN classification using trunk and access pcaps."""
import os
from pathlib import Path
import socket
import sys
from wire import frames


def check(root,e):
    a={e['AUDIO_IP'],e['RECEIVER_IP'],e['GM_IP']}
    c={e['CONTROL_IP'],e['CONTROL_PEER']}
    dual=bool(e['CONTROL_IF'])
    for port in ['trunk','rx0','ctrl0']:
        seen=set()
        for _,vid,p in frames(Path(root)/(port+'.pcap')):
            if port=='trunk' and e['MODE']!='baseline':
                assert vid in ([int(e['AUDIO_VLAN_ID'])]+([int(e['CONTROL_VLAN_ID'])] if dual else [])),(port,vid)
            else:
                assert vid is None
            if p[12:14]==b'\x08\x06':
                src=socket.inet_ntoa(p[28:32])
                proto='arp'
            elif p[12:14]==b'\x08\x00':
                src=socket.inet_ntoa(p[26:30])
                proto={1:'icmp',2:'igmp',17:'udp'}.get(p[23])
            else:
                continue
            if src=='0.0.0.0':
                continue
            assert src in a|c,src
            key='AUDIO' if src in a else 'CONTROL'
            if port=='trunk':
                assert key=='AUDIO' or dual
                if vid is not None:
                    assert vid==int(e[key+'_VLAN_ID']),(vid,src)
            else:
                assert (port=='rx0')==(src in a),(port,src)
            seen.add((key,proto))
        for key,access in [('AUDIO','rx0'),('CONTROL','ctrl0')]:
            if port in (access,'trunk') and (dual or key=='AUDIO'):
                for proto in ('arp','icmp','udp','igmp'):
                    assert (key,proto) in seen,(port,key,proto)
    print('PASS tags, access isolation, ARP, ICMP, UDP, IGMP')


if __name__=='__main__':
    check(sys.argv[1],os.environ)
