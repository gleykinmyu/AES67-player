"""Validated dotenv data. Never execute user configuration as shell code."""
import ipaddress as ip
import os
from pathlib import Path
import re
import shlex

MODES=('baseline','single','aes67','dual','load')


def read(path):
    result={}
    for line in Path(path).read_text().splitlines():
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        k,sep,v=line.partition('=')
        if not sep or not re.fullmatch('[A-Z][A-Z0-9_]*',k):
            raise ValueError('Invalid configuration key')
        result[k]=v.strip()
    return result


def config(overrides=None):
    d=read('.env.example')
    if Path('.env').exists():
        d.update({k:v for k,v in read('.env').items() if k in d})
    if overrides:
        d.update(overrides)
    def check(ok,what):
        if not ok:
            raise ValueError(what)
    mode=d['MODE']
    check(mode in MODES,'MODE')
    dual=mode in ('dual','load')
    av,cv=(int(d[x+'_VLAN_ID']) for x in ('AUDIO','CONTROL'))
    check(1<=av<=4094 and 1<=cv<=4094 and av!=cv,'VLAN ID')
    parent=d['PARENT_IF']
    check(parent!=d['WIFI_IF'] and parent!='lo','parent')
    d['AUDIO_IF']=parent if mode=='baseline' else f'{parent}.{av}'
    d['CONTROL_IF']=f'{parent}.{cv}' if dual else ''
    for f in [parent,d['WIFI_IF'],d['AUDIO_IF'],d['CONTROL_IF'] or parent]:
        check(re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_.-]{0,14}',f),'interface')
    a,c=[ip.IPv4Interface(d[k+'_CIDR']) for k in ('AUDIO','CONTROL')]
    check(not a.network.overlaps(c.network),'overlapping audio/control')
    peers=[d['RECEIVER_IP']]
    if parent=='a67pi':
        peers.append(d['GM_IP'])
    for network,addrs in [(a,peers),(c,[d['CONTROL_PEER']]+([d['CONTROL_GATEWAY']] if d['CONTROL_GATEWAY'] else []))]:
        values=[network.ip]+list(map(ip.IPv4Address,addrs))
        check(len(set(values))==len(values) and all(v in network.network and v not in (network.network.broadcast_address,network.network.network_address) and not (v.is_multicast or v.is_loopback or v.is_unspecified) for v in values),'address plan')
    d.update(AUDIO_IP=str(a.ip),CONTROL_IP=str(c.ip),AUDIO_PREFIX=str(a.network.prefixlen),CONTROL_PREFIX=str(c.network.prefixlen))
    for k in ['AUDIO_VLAN_ID','CONTROL_VLAN_ID','PTP_DOMAIN','RTP_PORT','PANEL_PORT','LOAD_SECONDS']:
        check(d[k].isdigit() and d[k]==str(int(d[k])),k)
    if dual:
        d['PANEL_IP']=str(c.ip)
    panel=ip.IPv4Address(d['PANEL_IP'])
    check(not panel.is_unspecified and not panel.is_multicast and panel not in a.network,'panel')
    check(ip.IPv4Address(d['MULTICAST_ADDRESS']) in ip.ip_network('239.69.0.0/16'),'Dante prefix')
    check(0<=int(d['PTP_DOMAIN'])<=127,'PTP domain')
    check(all(1024<=int(d[k])<=65535 for k in ['RTP_PORT','PANEL_PORT']) and int(d['RTP_PORT'])!=9875,'ports')
    check(re.fullmatch(r'[0-9]+(?:[.][0-9]+)?',d['MAX_JITTER_MS']) and 0<float(d['MAX_JITTER_MS'])<=1000,'jitter')
    check(re.fullmatch('[A-Za-z0-9_-]{1,31}',d['SOURCE_NAME']),'source')
    check([d[k] for k in ('SAMPLE_RATE','CHANNELS','ENCODING','PACKET_TIME_US','SAMPLES_PER_PACKET')]==['48000','4','L24','1000','48'],'unsupported PCM profile')
    check(re.fullmatch(r'[a-z_][a-z0-9_-]*@[a-zA-Z0-9.-]+',d['DEPLOY_HOST']),'deployment host')
    check(1<=int(d['LOAD_SECONDS'])<=3600 and re.fullmatch('[1-9][0-9]*[KM]',d['LOAD_RATE']),'load')
    return d


if __name__=='__main__':
    import sys
    opts={}
    if '--lab' in sys.argv:
        opts.update(PARENT_IF='a67pi',PANEL_IP='127.0.0.1',CONTROL_GATEWAY='')
    if os.getenv('A67_MODE'):
        opts['MODE']=os.environ['A67_MODE']
    d=config(opts)
    if '--lab' in sys.argv:
        d['PANEL_IP']='127.0.0.1'
    for k,v in d.items():
        print('export '+k+'='+shlex.quote(v))
