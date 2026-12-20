"""Isolated guest only. Use the same mmap writer with a 1 ms quantum for short rings."""
import sys,os,time
from pathlib import Path
assert Path('/etc/a67-disposable-vm').exists() and not any(Path('/sys/class/net').glob('*/device'))
sys.path.insert(0,'src')
import tones
ms=int(sys.argv[1])
assert ms in (5,10,20,40,80,100)
os.environ['QUEUE_MS']=str(ms)
code=Path('src/pcm.py').read_text()
assert 'duration_ms not in (20, 40)' in code
exec(compile(code.replace('duration_ms not in (20, 40)','duration_ms not in (5,10,20,40,80,100)'),'pcm-test','exec'))
Output.chunk=48
audio=Output()
print(Path('/proc/asound/RAVENNA/pcm0p/sub0/hw_params').read_text(),flush=True)
g=[10**(-1.5)]*4
block=tones.render(g,g)
slices=[bytearray(block[i:i+576]) for i in range(0,len(block),576)]
zero=bytearray(576)
start=time.monotonic()
i=0
while time.monotonic()-start<6:
    audio.wait()
    if i==1000:
        print('start',time.time(),flush=True)
    audio.write(slices[i%10] if i>=1000 else zero)
    i+=1
print('periods',i,'cpu',time.process_time())
