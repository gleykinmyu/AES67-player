"""Offline interleaving, routing and packet size check. No ALSA or network."""
import array, json, os, sys, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).parent/'src'))
import player, tones

n=tones.CHANNELS
mapping=json.loads((Path(__file__).parent/'config'/('status8.json' if n==8 else 'status.json')).read_text())['sources'][0]
assert mapping['map']==list(range(n))
assert mapping['codec']=='L24' and mapping['max_samples_per_packet']==48
assert 40+48*3*n<=1500
voices=[player.Voice() for _ in range(n)]
clips=[array.array('h',[v]*480*210) for v in (12000,15000,18000)]
silence=tones.render(tones.mute,tones.mute)
assert silence==bytes(480*3*n)
for i in range(n):
    player.apply(voices,dict(op='play',channel=i+1,file=i%3+1,db=-10-i))
for c in (0,n+1):
    try: player.apply(voices,dict(op='stop',channel=c))
    except ValueError: pass
    else: raise AssertionError('invalid channel')
times=[]
for j in range(200):
    start=time.perf_counter()
    block=player.mix(voices,clips,silence)
    times.append(1000*(time.perf_counter()-start))
    assert len(block)==n*3*480
    if j in (1,100,199):
        frame=b''.join(round(clips[i%3][0]*256*10**((-10-i)/20)).to_bytes(3,'little',signed=True) for i in range(n))
        assert block==frame*480
player.apply(voices,dict(op='stop',channel=n))
player.mix(voices,clips,silence)
assert player.mix(voices,clips,silence)==(frame[:-3]+bytes(3))*480
print(n,'channels OK, 200 blocks, IP bytes',40+48*3*n,'mix p99 ms',round(sorted(times)[197],3),'max',round(max(times),3))
