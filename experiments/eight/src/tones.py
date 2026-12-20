import json
import math
import os
import sys
from pathlib import Path

control = Path('/run/audio/levels')
CHANNELS = int(os.getenv('AUDIO_CHANNELS', '4'))
if CHANNELS not in (4,8):
    raise ValueError('AUDIO_CHANNELS must be 4 or 8')
freq = (400, 500, 600, 800, 900, 1000, 1100, 1200)[:CHANNELS]
# All oscillators complete whole cycles in 10 ms.
waves = [[math.sin(math.tau*f*i/48000) for f in freq] for i in range(480)]
mute = [0.0]*CHANNELS


def render(old, new):
    block = bytearray()
    for i, row in enumerate(waves):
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
    if ch != 'all' and ch not in {str(i+1) for i in range(CHANNELS)}:
        raise ValueError('Invalid channel')
    for i in range(CHANNELS):
        if ch in ('all', str(i+1)):
            levels[i] = db
    tmp = control.with_suffix('.'+str(os.getpid()))
    tmp.write_text(json.dumps(levels))
    tmp.replace(control)
    print(levels, file=sys.stderr)


def play():
    control.write_text(json.dumps([None]*CHANNELS))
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
