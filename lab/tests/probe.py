"""IPv4 membership and UDP checks for isolated namespaces only."""
import socket as s
import sys
import time
import os

if os.getenv('A67_ISOLATED_VM')!='1' or sys.platform!='linux':
    raise SystemExit('Use audioctl inside the offline lab')


def udp(addr,port,group=None):
    sock=s.socket(s.AF_INET,s.SOCK_DGRAM)
    sock.settimeout(5)
    sock.bind((group or addr,port))
    if group:
        sock.setsockopt(s.IPPROTO_IP,s.IP_ADD_MEMBERSHIP,s.inet_aton(group)+s.inet_aton(addr))
    return sock


op,ip,*args=sys.argv[1:]
group='239.192.67.1'
if op=='join':
    deadline=time.monotonic()+27
    r=udp(ip,int(args[1]),args[0])
    sap=udp(ip,9875,'239.255.255.255')
    assert len(r.recv(2048))==588
    sap.settimeout(22)
    assert b'L24/48000/4' in sap.recv(4096)
    time.sleep(max(0,deadline-time.monotonic()))
elif op=='listen':
    server=udp(ip,40670)
    listener=udp(ip,40671,group)
    data,peer=server.recvfrom(100)
    assert data==b'a67' and listener.recv(100)==b'multicast'
    server.sendto(b'ack',peer)
else:
    client=udp(ip,0)
    client.setsockopt(s.IPPROTO_IP,s.IP_MULTICAST_IF,s.inet_aton(ip))
    client.sendto(b'a67',(args[0],40670))
    client.sendto(b'multicast',(group,40671))
    assert client.recvfrom(100)==(b'ack',(args[0],40670))
