"""Exercise ALSA writes on null only, inside an isolated container."""
import os
import sys
import time
from pathlib import Path
assert not Path('/dev/snd').exists()
sys.path.insert(0,'/test/src')
import pcm, tones
original = pcm.call
def null_call(name,*args):
    if name == 'open':
        assert args[1]==b'hw:RAVENNA'
        args = (args[0], b'null', *args[2:])
    return original(name,*args)
pcm.call = null_call
dev=pcm.Output()
block=bytearray(tones.render([.01]*8,[.01]*8))
assert len(block)==11520
for _ in range(300):
    dev.wait()
    dev.write(block)
    time.sleep(.01)
pcm.call('close',dev.dev)
print('ALSA null S24_3LE 48000, 8 channels, 144000 frames OK')
