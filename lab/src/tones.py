import json
import math
import os
import sys
from pathlib import Path

control = Path('/run/audio/levels')
freq = (400, 500, 600, 800)
# All four oscillators complete whole cycles in 10 ms.
extended_freq = freq + (900,1000,1100,1200)
waves = {n:[[math.sin(math.tau*f*i/48000) for f in extended_freq[:n]] for i in range(480)]
         for n in (4,8)}
mute = [0.0]*4


def render(old, new):
    block = bytearray()
    if len(old)!=len(new) or len(old) not in waves:
        raise ValueError('Expected matching 4 or 8 channel gain vectors')
    for i, row in enumerate(waves[len(old)]):
        blend = (1-math.cos(math.pi*i/479))/2
        for x, a, b in zip(row, old, new):
            y = round(8388607*x*(a+(b-a)*blend))
            block.extend(y.to_bytes(3, 'little', signed=True))
    return bytes(block)


def change(ch, level):
    levels = json.loads(control.read_text())
    db = None if level == 'off' else float(level)
    if db is not None and not -120 <= db <= 0:
        raise ValueError('Expected -120..0 dBFS')
    if ch not in ['all','1','2','3','4']:
        raise ValueError('Expected all or 1..4')
    for i in range(4):
        if ch in ('all', str(i+1)):
            levels[i] = db
    tmp = control.with_suffix('.'+str(os.getpid()))
    tmp.write_text(json.dumps(levels))
    tmp.replace(control)
    print(levels, file=sys.stderr)


def play():
    control.write_text(json.dumps([None]*4))
    old = mute
    steady = render(old, old)
    while True:
        new = [0 if x is None else 10**(x/20) for x in json.loads(control.read_text())]
        if old != new:
            sys.stdout.buffer.write(render(old, new))
            steady = render(new, new)
            old = new
        else:
            sys.stdout.buffer.write(steady)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        play()
    else:
        change(*sys.argv[1:])
