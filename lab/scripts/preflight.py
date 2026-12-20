"""Listen for a single consistent PTPv2 source and multicast conflicts."""
import re
import select
import socket
import sys
import time


class Observation:
    def __init__(self,group,rtp,domain):
        self.group=group
        self.rtp=rtp
        self.domain=domain
        self.clocks={}

    def feed(self,port,p,peer,now):
        if port==self.rtp or (port==9875 and re.search(rb'(?<![0-9.])'+re.escape(self.group.encode())+rb'(?![0-9.])',p)):
            raise SystemExit('Multicast conflict: '+peer)
        if port not in (319,320) or len(p)<34 or p[1]&15!=2 or p[4]!=self.domain:
            return
        msg=p[0]&15
        size=int.from_bytes(p[2:4],'big')
        if size>len(p) or (port,msg) not in ((319,0),(320,11)) or size<(44 if msg==0 else 64):
            return
        key=(peer,bytes(p[20:30]))
        clock=self.clocks.setdefault(key,{'seq':set(),'sync':None,'announce':None})
        if msg==0:
            clock['seq'].add(bytes(p[30:32]))
            clock['sync']=now
        else:
            clock['announce']=now

    def ready(self,now):
        active=[c for c in self.clocks.values() if c['sync'] is not None and now-c['sync']<4]
        return (len(active)==1 and len(active[0]['seq'])>=3 and active[0]['announce'] is not None
                and now-active[0]['announce']<10)


def listen(ip,nic,group_addr,rtp,domain):
    check=Observation(group_addr,rtp,domain)
    sockets={}
    for group,port in [(group_addr,rtp),('239.255.255.255',9875),('224.0.1.129',319),('224.0.1.129',320)]:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,nic.encode()+b'\0')
        s.bind((group,port))
        s.setsockopt(socket.IPPROTO_IP,socket.IP_ADD_MEMBERSHIP,socket.inet_aton(group)+socket.inet_aton(ip))
        sockets[s]=port
    deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        for s in select.select(list(sockets),[],[],1)[0]:
            p,peer=s.recvfrom(65535)
            check.feed(sockets[s],p,peer[0],time.monotonic())
    if not check.ready(time.monotonic()):
        sys.exit('Missing or ambiguous PTPv2 Announce/Sync')
    print('PTPv2 detected. No observed group conflict.')


if __name__=='__main__':
    listen(*sys.argv[1:4],int(sys.argv[4]),int(sys.argv[5]))
