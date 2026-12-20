import math
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import tones


def measure(data, order, target=-30):
    assert len(data)%12 == 0
    for c, f in enumerate((400,500,600,800)):
        y = [int.from_bytes(data[i:i+3], order, signed=True) for i in range(c*3,len(data),12)]
        db = 20*math.log10(max(map(abs,y))/8388607)
        crossings = [i for i in range(1,len(y)) if y[i-1]<=0<y[i]]
        hz = 48000*(len(crossings)-1)/(crossings[-1]-crossings[0])
        print(c+1, round(hz,3),round(db,3))
        for other in (400,500,600,800):
            if other!=f:
                # One 10 ms period contains integral cycles at every test frequency.
                for func in (math.cos,math.sin):
                    assert abs(sum(x*func(math.tau*other*i/48000) for i,x in enumerate(y))/len(y))<2
        assert abs(hz-f)<0.1 and abs(db-target)<0.1
        assert max(abs(a-b) for a,b in zip(y,y[1:])) < 0.12*max(y)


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
    for c in range(4):
        isolated=z.copy()
        isolated[c]=g[c]
        raw=b''.join(tones.render(a,b) for a,b in [(z,isolated),(isolated,isolated),(isolated,z),(z,z)])
        for j in range(4):
            vals=[int.from_bytes(raw[k:k+3],'little',signed=True) for k in range(j*3,len(raw),12)]
            assert any(vals)==(j==c) and not any(vals[-480:])
            assert max(abs(x-y) for x,y in zip(vals,vals[1:]))<32000
    eight=tones.render(g*2,g*2)
    assert len(eight)==11520
    assert b''.join(eight[i:i+12] for i in range(0,len(eight),24))==tones.render(g,g)
    assert tones.render(z*2,z*2)==bytes(11520)
    print('PASS 8-channel PCM expansion')
    if len(sys.argv)>1:
        import wave
        channels=int(sys.argv[2]) if len(sys.argv)>2 else 4
        assert channels in (4,8)
        z=z*(channels//4)
        g=g*(channels//4)
        with wave.open(sys.argv[1],'wb') as out:
            out.setparams((channels,3,48000,0,'NONE',''))
            out.writeframes(tones.render(z,g)+tones.render(g,g)*998+tones.render(g,z))
    print('PASS PCM')
