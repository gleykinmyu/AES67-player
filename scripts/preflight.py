import select
import socket
import sys
import time

ip,iface,rtp=sys.argv[1:]
address=rtp.encode()
sockets={}
for group,port in [(rtp,5004),('239.255.255.255',9875),('224.0.1.129',319),('224.0.1.129',320)]:
    s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    s.setsockopt(socket.SOL_SOCKET,socket.SO_BINDTODEVICE,iface.encode()+b'\0')
    s.bind((group,port))
    s.setsockopt(socket.IPPROTO_IP,socket.IP_ADD_MEMBERSHIP,socket.inet_aton(group)+socket.inet_aton(ip))
    sockets[s]=port

deadline=time.monotonic()+90
sync=[]
announce=False
seen=set()
while time.monotonic()<deadline:
    for s in select.select(list(sockets),[],[],1)[0]:
        p,peer=s.recvfrom(65535)
        port=sockets[s]
        if port==5004 or (port==9875 and address+b'/' in p):
            sys.exit('Multicast conflict: '+str(peer))
        if port==9875:
            if address in p.split(b'\n'):
                sys.exit('SAP conflict')
            if address+b'\n' in p.replace(b'\r',b'') or address+b' ' in p:
                sys.exit('SAP conflict')
            continue
        if len(p)<34:
            continue
        version=p[1]&15
        key=(peer[0],version,p[4] if version==2 else None)
        if key not in seen:
            print('PTP source, version, domain',key,flush=True)
            seen.add(key)
        if version==2 and p[4]==0:
            if p[0]&15==0:
                sync.append(time.monotonic())
            if p[0]&15==11:
                announce=True
if not announce or len(sync)<3 or time.monotonic()-sync[-1]>4:
    sys.exit('Missing PTPv2 domain 0 Announce/Sync')
print('PTPv2 detected. No observed group conflict.')
