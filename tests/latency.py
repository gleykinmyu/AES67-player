"""Live test on CH1 only. Requires a safe output path, the foyer track and sudo tcpdump."""
import array
import json
import os
from pathlib import Path
import struct
import subprocess
import time
import urllib.request
from wire import packets

os.chdir(Path(__file__).resolve().parents[1])
key=Path('state/panel.key').read_text().strip()
addr=subprocess.check_output(['docker','compose','port','control','8080'],text=True).strip()
cfg=json.loads(subprocess.check_output(['docker','compose','config','--format','json']))['services']['audio']
iface=cfg['environment']['AUDIO_IF']
config=next((v['source'] for v in cfg['volumes'] if v['target']=='/config/status.json'),'config/status.json')
source,=json.loads(Path(config).read_text())['sources']
group=source['address']
stride=3*len(source['map'])
track='0000000000000001'
path='state/latency.pcap'
def post(op,db=-49):
    body=json.dumps(dict(op=op,channel=1,track=track,loop=False,db=db)).encode()
    req=urllib.request.Request('http://'+addr+'/api',body,{'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=3) as r:
        return json.load(r)

status=post('status')
assert status['ready'] and not any(v['file'] for v in status['channels'][1:])
assert status['channels'][0]['track'] in (None,track)
if status['channels'][0]['file']:
    post('stop')
    time.sleep(3.5)
with open(path,'wb') as f:
    cap=subprocess.Popen(['sudo','-n','timeout','-s','INT','8','tcpdump','-pni',iface,'-Q','out','-w','-','udp dst port 5004 and dst host '+group],stdout=f)
    time.sleep(.85)
    assert cap.poll() is None
    try:
        start=time.time()
        post('music')
        time.sleep(2.0)
        gain=time.time()
        post('gain',-60)
        time.sleep(2.0)
    finally:
        stop=time.time()
        post('stop')
    assert cap.wait(timeout=10)==124
r=[(t,*struct.unpack('!HII',p[2:12]),[int.from_bytes(p[i:i+3],'big',signed=True) for i in range(12,len(p),stride)]) for t,d,port,p in packets(path)]
nz=[i for i,row in enumerate(r) if any(row[-1])]
assert nz and nz[-1]<len(r)-200
a,b=nz[0],nz[-1]
print('packets',len(r),'seq errors',sum((y[1]-x[1])%65536!=1 for x,y in zip(r,r[1:])), 'timestamp errors',sum((y[2]-x[2])%2**32!=48 for x,y in zip(r,r[1:])), 'SSRCs',len({x[3] for x in r}))
print('start to first signal ms',round((r[a][0]-start)*1000,2),'stop to silence ms',round((r[b+1][0]-stop)*1000,2))
# Align the known sample sequence to allow for silence at the start of the recording.
with next(Path('state/media/music').glob(track+'_*.pcm')).open('rb') as f:
    src=array.array('h',f.read(6*96000))
def error(j,i,db):
    return sum(abs(round(x*256*10**(db/20))-y) for x,y in zip(src[(j-i)*48:(j-i+1)*48],r[j][-1]))
i=min(range(max(a-100,0),a+1),key=lambda i:error(a+400,i,-49))
j=next(j for j in range(i+1400,b-10) if error(j,i,-60)<error(j,i,-49))
print('start to aligned audio ms',round((r[i][0]-start)*1000,2),'gain to ramp midpoint ms',round((r[j][0]-gain)*1000,2))
print('matching reference', error(a+400,i,-49)==0,error(b-300,i,-60)==0)
