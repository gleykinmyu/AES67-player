"""Check file mapping without opening ALSA or sending audio."""
from pathlib import Path
import sys
import array
base = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base/'src'))
import player as p

clips=[p.load(base/'state/media'/f'{n}.wav') for n in range(1,4)]
v=[p.Voice() for _ in range(4)]
for n in range(1,4):
    p.apply(v,dict(op='play',channel=n+1,file=n,db=-24))
for i in range(950):
    raw=p.mix(v,clips,bytes(5760))
    assert len(raw)==5760
    if i in (0,15,120,400,750,825,879,945):
        for ch in range(4):
            data=[int.from_bytes(raw[j:j+3],'little',signed=True) for j in range(ch*3,5760,12)]
            if ch==0 or i*480>=len(clips[ch-1]):
                assert not any(data)
            elif i>0:
                assert data==[round(x*256*10**(-24/20)) for x in clips[ch-1][480*i:480*(i+1)]]
assert not any(x.file for x in v)
print('PASS simultaneous playback, routing, gain, EOF')
