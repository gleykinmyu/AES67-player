"""Exercise configuration and analyzers without a Linux host."""
from pathlib import Path
import socket
import struct
import tempfile
import sys
import contextlib
import io

sys.path[:0]=['scripts','src']
import settings
import render
import tags
import audio
import wire
import network


def reject(func,*args):
    try:
        func(*args)
    except (AssertionError,ValueError,SystemExit):
        return
    raise AssertionError('unexpected acceptance')


def capture(root,env,fault):
    for port in ('trunk','rx0','ctrl0'):
        with (root/(port+'.pcap')).open('wb') as out:
            out.write(struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,65535,1))
            for key in ('AUDIO','CONTROL'):
                if key=='CONTROL' and not env['CONTROL_IF']:
                    continue
                if port=='rx0' and key=='CONTROL' and fault!='leak':
                    continue
                if port=='ctrl0' and key=='AUDIO':
                    continue
                tag=b''
                if port=='trunk' and env['MODE']!='baseline' and fault!='untagged':
                    tag=struct.pack('!HH',0x8100,int(env[key+'_VLAN_ID'])+(fault=='vid'))
                for proto in (0,1,2,17):
                    if fault=='igmp' and proto==2:
                        continue
                    p=bytearray(46)
                    p[12:14]=b'\x08\x00' if proto else b'\x08\x06'
                    p[23]=proto
                    offset=26 if proto else 28
                    p[offset:offset+4]=socket.inet_aton(env[key+'_IP'])
                    frame=p[:12]+tag+p[12:]
                    out.write(struct.pack('<IIII',0,0,len(frame),len(frame))+frame)


defaults=settings.read('.env.example')
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    for mode in settings.MODES:
        env=settings.config(dict(defaults,MODE=mode))
        daemon,status=render.render(env,'config')
        source=status['sources'][0]
        assert daemon['interface_name']==('eth0' if mode=='baseline' else 'eth0.20')
        assert bool(env['CONTROL_IF'])==(mode in ('dual','load'))
        assert source['map']==list(range(4)) and source['max_samples_per_packet']==48
        assert source['codec']=='L24' and daemon['sample_rate']==48000
        capture(root,env,None)
        tags.check(root,env)
        print('PASS profile',mode)
    for fault in ('leak','vid','igmp','untagged'):
        capture(root,env,fault)
        reject(tags.check,root,env)
        print('PASS reject',fault)
    for k,v in [('PARENT_IF','wlan0'),('AUDIO_VLAN_ID','0'),('CONTROL_VLAN_ID','20'),
                ('AUDIO_CIDR','198.51.100.5/24'),('CONTROL_GATEWAY','203.0.113.3'),
                ('PTP_DOMAIN','128'),('MULTICAST_ADDRESS','224.0.1.129'),
                ('SOURCE_NAME','$(id)'),('CHANNELS','8'),('PARENT_IF','abcdefghijklmno')]:
        reject(settings.config,dict(defaults,MODE='dual',**{k:v}))
    alt=settings.config(dict(defaults,MODE='dual',AUDIO_VLAN_ID='200',MULTICAST_ADDRESS='239.69.22.33',PTP_DOMAIN='5',RTP_PORT='5100'))
    d,s=render.render(alt,'config')
    assert d['interface_name']=='eth0.200' and d['ptp_domain']==5 and d['rtp_port']==5100
    assert s['sources'][0]['address']=='239.69.22.33'
    print('PASS config validation and templates')

raw=audio.tones.render([10**-1.5]*4,[10**-1.5]*4)
for fault in ('swap','crosstalk','gain'):
    damaged=bytearray(raw)
    for i in range(0,len(raw),12):
        x,y=[int.from_bytes(raw[j:j+3],'little',signed=True) for j in (i,i+3)]
        n={'swap':y,'crosstalk':x+y//1000,'gain':x//2}[fault]
        damaged[i:i+3]=n.to_bytes(3,'little',signed=True)
    with contextlib.redirect_stdout(io.StringIO()):
        reject(audio.measure,damaged*20,'little')
    print('PASS reject',fault)

# Feed controlled iproute2 JSON to the read-only checker.
def route_fixture(*args):
    nic=args[-1]
    if args[0]=='address':
        return [{'addr_info':[{}] if mistake=='parent' else []}]
    if args[0]=='-d':
        vid=int(nic.split('.')[-1])
        return [{'flags':['LOWER_UP'],'link':'eth0','linkinfo':{'info_kind':'vlan',
                'info_data':{'id':vid+(mistake=='wrong-tag'),'protocol':'802.1Q'}}}]
    if args[0]=='addr':
        source=env['CONTROL_IP' if nic==env['CONTROL_IF'] else 'AUDIO_IP']
        return [{'addr_info':[dict(local=source,prefixlen=24,family='inet')]}]
    if nic=='default':
        return [{'dev':env['AUDIO_IF'] if mistake=='gateway' else 'wlan0'}]
    if args[2]==env['CONTROL_PEER']:
        return [dict(dev=env['CONTROL_IF'],prefsrc=env['CONTROL_IP'])]
    return [dict(dev='wlan0' if mistake=='wifi' else env['AUDIO_IF'],prefsrc=env['AUDIO_IP'])]


network.ip=route_fixture
mistake=None
network.check(env)
for mistake in ('parent','wrong-tag','gateway','wifi'):
    reject(network.check,env)
    print('PASS reject route fixture',mistake)

from preflight import Observation
obs=Observation(wire.group,wire.rtp,0)
for i in range(3):
    sync=bytearray(44)
    sync[1]=2
    sync[3]=44
    sync[31]=i
    obs.feed(319,sync,'a',i)
    obs.feed(319,sync,'a',i)
assert not obs.ready(3)
announce=bytearray(64)
announce[:5]=bytes([11,2,0,64,1])
obs.feed(320,announce,'a',2)
assert not obs.ready(3)
announce[4]=0
obs.feed(320,announce,'b',2)
assert not obs.ready(3)
obs.feed(320,announce,'a',2)
assert obs.ready(3) and not obs.ready(7)
obs.feed(319,sync,'b',3)
assert not obs.ready(3)
reject(obs.feed,9875,b'c=IN IP4 239.69.42.10/1','a',4)
obs.feed(9875,b'c=IN IP4 239.69.42.100/1','a',4)
reject(obs.feed,5004,b'','a',4)
print('PASS PTP header, domain, expiry, clock identity, conflict filters')

import stream_tags
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    header=struct.pack('<IHHIIII',0xa1b2c3d4,2,4,0,0,65535,1)
    control=root/'ctrl0.pcap'
    trunk=root/'trunk.pcap'
    control.write_bytes(header)
    body=bytearray()
    for dst,port in [(wire.group,wire.rtp),('239.255.255.255',9875),('224.0.1.129',319),('224.0.1.129',320)]:
        ip=bytearray(20)
        ip[0]=69
        ip[9]=17
        ip[16:]=socket.inet_aton(dst)
        frame=bytes(12)+struct.pack('!HHH',0x8100,20,0x800)+ip+struct.pack('!4H',1234,port,8,0)
        body.extend(struct.pack('<IIII',1,0,len(frame),len(frame))+frame)
    trunk.write_bytes(header+body)
    stream_tags.check(root,env)
    control.write_bytes(header+body)
    reject(stream_tags.check,root,env)
    control.write_bytes(header)
    body[31]=10
    trunk.write_bytes(header+body)
    reject(stream_tags.check,root,env)
    print('PASS reject wrong audio VLAN and leaked traffic fixtures')
