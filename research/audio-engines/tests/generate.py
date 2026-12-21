from pathlib import Path
import subprocess as sp, wave, sys
import numpy as np
R=48000
D=Path("work")
def wav(name,x):
    with wave.open(str(D/name),"wb") as f:
        f.setparams((1 if x.ndim==1 else x.shape[1],2,R,0,"NONE",""))
        f.writeframes(np.round(x*32767).astype("<i2").tobytes())
def ff(*args):
    sp.run(["ffmpeg","-v","error","-y",*map(str,args)],check=True)
def tone(i,n):
    return .125*np.sin(2*np.pi*(400+i*100)*np.arange(n)/R)
def generate(long=False):
    D.mkdir(exist_ok=True)
    for i in range(16): wav(f"{i}.wav",tone(i,R*5))
    for ms in (100,1000,5000,15000,60000): wav(f"m{ms}.wav",tone(0,ms*48))
    wav("eight.wav",np.stack([tone(i,R*3) for i in range(8)],axis=1))
    wav("silence.wav",np.zeros(R))
    impulses=np.zeros(R)
    impulses[[0,777,23999,47001]]=.75
    wav("impulse.wav",impulses)
    wav("noise.wav",np.random.default_rng(67).uniform(-.2,.2,R))
    (D/"bad.wav").write_bytes(b"RIFF"+bytes(44))
    for name,codec in {"24.wav":"pcm_s24le","32.wav":"pcm_s32le","float.wav":"pcm_f32le","a.flac":"flac","a.mp3":"libmp3lame","a.m4a":"aac","a.ogg":"libvorbis","a.opus":"libopus","a.aiff":"pcm_s16be"}.items():
        ff("-i",D/"0.wav","-c:a",codec,D/name)
    for r in [44100,96000]:
        ff("-i",D/"0.wav","-ar",r,"-ac",2,D/f"{r}.wav")
    if long:
        for m in (10,60,120):
            # One marker per second, amplitude encodes absolute second.
            ff("-f","lavfi","-i","aevalsrc=if(eq(mod(n\\,48000)\\,0)\\,(1+floor(t))/8192\\,0):s=48000", "-t",60*m,"-sample_fmt","s16",D/f"{m}min.flac")
if __name__=="__main__": generate("--long" in sys.argv)
