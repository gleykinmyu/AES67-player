"""Run only inside a disposable network-none container without ALSA devices."""
from pathlib import Path
import json
import subprocess
# Legacy four-channel HTTP checks. For the current panel use scripts/test-panel.sh.
import sys
import time
import urllib.request
import os
from threading import Thread

assert not Path('/dev/snd').exists()
assert not Path('/control/player.sock').exists()
Path('/key').write_text('isolated-testing-only')
sys.path.insert(0,'/app')
import player
if (player.MUSIC/'0000000000000001_Вечер в фойе.pcm').exists():
    track=player.open_track('0000000000000001')
    assert len(track)==720*48000
    for t in (5,180,360,540,710):
        assert max(track[t*48000:(t+1)*48000])>200
    os.write(2,b'PASS 720 s music, five non-silent windows\n')
player.MUSIC=Path('/music')
player.clock=True
player.check=lambda: None
seen=set()


class Output:
    def write(self,data):
        seen.add(tuple(any(data[j*3+2::12]) for j in range(4)))
        time.sleep(.010)


class Stub:
    buffer=Output()


player.sys.stdout=Stub()
Thread(target=player.main,daemon=True).start()
panel=subprocess.Popen(['/usr/bin/python3','-B','/panel/server.py'])


def command(op,channel=1,file=1,db=-24,**kw):
    body=json.dumps(dict(op=op,channel=channel,file=file,db=db,**kw)).encode()
    req=urllib.request.Request('http://127.0.0.1:8067/api',body,{'Authorization':'Bearer isolated-testing-only','Content-Type':'application/json'})
    return json.load(urllib.request.urlopen(req,timeout=2))


try:
    time.sleep(1)
    assert command('status')['ready']
    headers={'Authorization':'Bearer isolated-testing-only','X-Title':'demo'}
    raw=(b'\x00\x40'*24000)
    req=urllib.request.Request('http://127.0.0.1:8067/upload',raw,headers)
    tid=json.load(urllib.request.urlopen(req,timeout=2))['id']
    req=urllib.request.Request('http://127.0.0.1:8067/music',b'',headers)
    assert json.load(urllib.request.urlopen(req,timeout=2))[0]['duration']==.5
    command('music',track=tid,loop=True)
    for f in (1,2,3):
        command('play',f+1,f)
    time.sleep(.65)
    assert (1,1,1,1) in seen and command('status')['channels'][0]['track']==tid
    command('repeat',loop=False)
    time.sleep(.65)
    assert not command('status')['channels'][0]['file']
    assert (0,1,1,1) in seen
    os.write(2,b'PASS upload, concurrent music + 3 bells, loop and EOF\n')
    command('stop',3)
    command('gain',2,1,-38)
    time.sleep(.25)
    assert (0,1,0,1) in seen
    assert command('status')['channels'][1]['db']==-38
    command('play',1,3)
    time.sleep(.5)
    assert (1,1,0,1) in seen
    command('panic')
    time.sleep(.15)
    assert not any(c['file'] for c in command('status')['channels'])
    os.write(2,b'PASS HTTP, socket, independent routes, level, stop, panic\n')
finally:
    panel.terminate()
    panel.wait()
    sys.stdout=sys.__stdout__
