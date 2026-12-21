from run import *
files=["0.wav","24.wav","32.wav","float.wav","a.flac","a.mp3","a.m4a","a.ogg","a.opus","a.aiff","44100.wav","96000.wav"]
script=D/"formats.liq"
script.write_text('settings.frame.audio.samplerate := 48000\nsettings.frame.audio.channels := 1\n'+
  '\n'.join(f'output.file(%wav(channels=1,samplerate=48000), "work/f{i}.wav", single("work/{f}"))' for i,f in enumerate(files)))
outputs=[D/f"f{i}.wav" for i in range(len(files))]
for p in outputs:p.unlink(missing_ok=True)
p=sp.Popen(["liquidsoap",str(script)],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
try:
    for _ in range(1200):
        if p.poll()!=None or all(x.exists() and x.stat().st_size>120000 for x in outputs):break
        time.sleep(.1)
finally:
    p.terminate();p.wait(15)
result={}
for f,x in zip(files,outputs):
    if not x.exists():continue
    with wave.open(str(x)) as w:
        y=np.frombuffer(w.readframes(48000),"<i2")/32768.
        if len(y)==48000:result[f]=dict(hz=freq(y),peak=peak(y),rms=rms(y))
save("liq_formats",result)
