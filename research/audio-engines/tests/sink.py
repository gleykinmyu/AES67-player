"""Virtual ALSA transport test. No hardware device name is accepted."""
from run import *
for name in ["ma","gst","base"]:
    data=[]
    errors=[]
    with Engine(name,8) as e:
        for i in range(8):e.playMusic(i,path(i),unit[i])
        for _ in range(5):
            y=e.read(100)
            packed=np.rint(y*8388608).astype("<i4").view("u1").reshape(-1,4)[:,:3]
            data.append(packed.tobytes())
            target=np.stack([tone(i,48000) for i in range(8)],axis=1)
            errors.append(peak(y[480:-480]-target[480:-480]))
    p=sp.run(["work/null","pcm"],input=b"".join(data),capture_output=True,check=True)
    actual=list(csv.reader(p.stdout.decode().splitlines()))
    save("null-"+name,dict(status="PASS" if max(errors)<.00005 and len(actual)==5 else "FAIL",
        type="OFFLINE PCM",errors=errors,ms_buffer_period=actual))
