settings.frame.audio.samplerate := 48000
settings.frame.audio.channels := 8
settings.log.stdout := true
s = single("work/eight.wav")
output.file(%wav(channels=8, samplerate=48000), "work/liq.wav", s)
