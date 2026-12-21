"""Synthetic, redistributable fixtures; no material from the venue."""
import numpy as np, subprocess as sp, wave, sys
from pathlib import Path
D=Path("inputs")
D.mkdir(exist_ok=True)
def ff(*args):
    sp.run(["ffmpeg","-y","-loglevel","error",*map(str,args)],check=True)
def wav(name,y):
    with wave.open(str(D/name),"wb") as f:
        f.setparams((1 if y.ndim==1 else y.shape[1],2,48000,0,"NONE",""))
        f.writeframes(np.rint(np.clip(y,-1,1)*32767).astype("<i2").tobytes())
t=np.arange(48000*8)/48000
wav("ref.wav",.3*np.sin(2*np.pi*997*t))
wav("silent.wav",0*t)
wav("short.wav",.3*np.sin(2*np.pi*400*t[:4800]))
wav("quiet.wav",.0001*np.sin(2*np.pi*997*t))
wav("range.wav",np.sin(2*np.pi*997*t)*np.where(t>4,.9,.001))
wav("stereo.wav",np.stack([.4*np.sin(2*np.pi*f*t) for f in (400,1500)],axis=1))
noise=np.random.default_rng(67).uniform(-.4,.4,len(t))
wav("random.wav",noise)
for i in range(3):
    y=np.zeros_like(t)
    for j,key in enumerate([0,5,7,3,0,4,7,0]):
        z=t[j*48000:(j+1)*48000]-j
        for step in [0,4,7]:
            hz=220*2**((key+step+2*i)/12)
            y[j*48000:(j+1)*48000]+=.16*np.sin(2*np.pi*hz*z)*np.minimum(z*60,1)*np.exp(-3*z)*np.minimum(1,(1-z)*50)
    wav(f"music{i}.wav",y)
    ff("-i",D/f"music{i}.wav",D/f"music{i}.flac")
for i,text in enumerate(["Уважаемые зрители, просим вас пройти в зал. До начала спектакля осталось пять минут.","До начала представления осталось две минуты. Пожалуйста, выключите мобильные телефоны."]):
    sp.run(["espeak-ng","-v","ru","-w",str(D/"voice.wav"),text],check=True)
    ff("-i",D/"voice.wav","-ar",48000,D/f"speech{i}.wav")
for f,c in {"24.wav":"pcm_s24le","32.wav":"pcm_s32le","float.wav":"pcm_f32le","ref.flac":"flac","ref.mp3":"libmp3lame","ref.m4a":"aac","ref.aac":"aac","ref.ogg":"libvorbis","ref.opus":"libopus","ref.aiff":"pcm_s16be"}.items():
    ff("-i",D/"ref.wav","-c:a",c,D/f)
for r in (44100,96000):ff("-i",D/"stereo.wav","-ar",r,D/f"{r}.wav")
(D/"bad.wav").write_bytes(b"RIFF"+bytes(64))
if "--long" in sys.argv:
    ff("-f","lavfi","-i",r"aevalsrc=if(eq(mod(n\,48000)\,0)\,(1+floor(t))/8192\,0):s=48000","-t",7320,"-sample_fmt","s16",D/"long.flac")
