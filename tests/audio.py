import math
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import tones


def measure(data, order, target=-30,channels=4):
    stride=3*channels
    assert len(data)%stride == 0
    for c, f in enumerate((400,500,600,800,900,1000,1100,1200)[:channels]):
        y = [int.from_bytes(data[i:i+3], order, signed=True) for i in range(c*3,len(data),stride)]
        db = 20*math.log10(max(map(abs,y))/8388607)
        crossings = [i for i in range(1,len(y)) if y[i-1]<=0<y[i]]
        hz = 48000*(len(crossings)-1)/(crossings[-1]-crossings[0])
        print(c+1, round(hz,3),round(db,3))
        assert abs(hz-f)<0.1 and abs(db-target)<0.1
        assert max(abs(a-b) for a,b in zip(y,y[1:])) < (0.12 if f<=800 else 0.17)*max(y)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        tones.control=Path(tmp)/'levels'
        tones.control.write_text('[null,null,null,null]')
        tones.change('all','-30')
        tones.change('2','off')
        assert tones.control.read_text()=='[-30.0, null, -30.0, -30.0]'
    z=tones.mute
    g=[10**(-1.5)]*4
    assert tones.render(z,z)==bytes(5760)
    measure(tones.render(g,g)*100,'little')
    for a,b in [(g,z),(z,g)]:
        r=tones.render(a,b)
        assert r[:12]==tones.render(a,a)[:12] and r[-12:]==tones.render(b,b)[-12:]
    print('PASS PCM')
