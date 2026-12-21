settings.frame.audio.samplerate := 48000
settings.frame.audio.channels := 1
def channel(n)
  s = single("work/#{n}.wav")
  output.file(%wav(channels=1,samplerate=48000), "work/out#{n}.wav", s)
end
list.iter(channel,[0,1,2,3,4,5,6,7])
