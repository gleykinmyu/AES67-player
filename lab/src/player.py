"""Four mono WAV voices feeding the existing uninterrupted ALSA pipe."""
import array
import json
import math
import mmap
import re
import os
from pathlib import Path
import queue
import socketserver
import sys
import threading
import time
import urllib.request
import wave

import tones

RATE = 48000
N = 480
MUSIC = Path('/media/music')
SOCKET = '/control/player.sock'
RAMP = [(1 - math.cos(math.pi * i / (N - 1))) / 2 for i in range(N)]
ZERO = bytes(N * 3)
commands = queue.Queue(16)
clock = False
snapshot = {}


def load(path):
    with wave.open(str(path)) as f:
        if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1, RATE, 2):
            raise ValueError(path)
        samples = array.array('h', f.readframes(f.getnframes()))
        if sys.byteorder != 'little':
            samples.byteswap()
        return samples


def open_track(track):
    if not isinstance(track,str) or not re.fullmatch('[a-f0-9]{16}',track):
        raise ValueError()
    path = next(MUSIC.glob(track+'_*.pcm'))
    with path.open('rb') as f:
        return memoryview(mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ)).cast('h')


class Voice:
    def __init__(self):
        self.file = 0
        self.pos = 0
        self.db = -24
        self.gain = 0
        self.pending = None
        self.track = None
        self.music = None
        self.loop = False

    def block(self, clips):
        if not self.file and self.pending:
            self.file, self.db, *extra = self.pending
            if extra:
                self.track, self.music, self.loop = extra
            self.pending = None
            self.pos = 0
        if not self.file:
            return ZERO
        data = self.music if self.file == 4 else clips[self.file-1]
        left = len(data) - self.pos
        target = 0 if self.pending is not None else 10**(self.db/20)
        chunk = data[self.pos:self.pos+N]
        values = array.array('i')
        for i, x in enumerate(chunk):
            gain = self.gain + (target-self.gain)*RAMP[i]
            gain *= RAMP[min(N-1, left-i-1)]
            values.append(round(x*256*gain))
        self.pos += len(chunk)
        self.gain = target
        if self.pos >= len(data) or target == 0:
            if self.file == 4 and self.loop and self.pending is None:
                self.pending = (4, self.db, self.track, self.music, True)
            self.track = self.music = None
            self.loop = False
            self.file = self.pos = self.gain = 0
        if sys.byteorder != 'little':
            values.byteswap()
        block = bytearray(values.tobytes())
        del block[3::4]
        return bytes(block).ljust(N*3,b'\0')


def mix(voices, clips, tone):
    result = bytearray(tone)
    for c, voice in enumerate(voices):
        if voice.file or voice.pending:
            pcm = voice.block(clips)
            for b in range(3):
                result[c*3+b::12] = pcm[b::3]
    return result


def apply(voices, cmd):
    op = cmd['op']
    if op == 'panic':
        tones.change('all', 'off')
        for v in voices:
            v.pending = ()
        return
    c = cmd['channel']
    if type(c) != int or c not in range(1,5):
        raise ValueError()
    v = voices[c-1]
    if op == 'stop':
        v.pending = ()
        return
    if op == 'repeat' and c == 1 and v.file == 4:
        v.loop = cmd['loop'] is True
        return
    db = cmd['db']
    if type(db) != int or not -60 <= db <= 0:
        raise ValueError()
    if op == 'gain':
        if cmd.get('file', v.file) != v.file or cmd.get('track', v.track) != v.track:
            return
        v.db = db
    elif op == 'music' and c == 1:
        v.pending = (4, db, cmd['track'], cmd['_samples'], cmd['loop'] is True)
    elif op == 'play' and type(cmd['file']) == int and cmd['file'] in (1,2,3):
        v.pending = (cmd['file'], db)
    else:
        raise ValueError()


class Request(socketserver.StreamRequestHandler):
    timeout = 1
    def handle(self):
        try:
            cmd = json.loads(self.rfile.readline(1024))
            if cmd['op'] != 'status':
                if cmd['op'] in ('play','gain','music') and (not clock or any(x is not None for x in snapshot['tones'])):
                    raise ValueError()
                if cmd['op']=='play' and not snapshot['lengths'][cmd['file']-1]:
                    raise ValueError()
                if cmd['op'] == 'music':
                    cmd['_samples'] = open_track(cmd['track'])
                ack = queue.Queue(1)
                commands.put_nowait((time.monotonic()+0.5, cmd, ack))
                if not ack.get(timeout=0.8):
                    raise ValueError()
            result = dict(snapshot, ready=clock and time.monotonic()-snapshot['tick'] < 0.5)
        except Exception:
            result = {'error':True}
        self.wfile.write(json.dumps(result).encode()+b'\n')


def check():
    global clock
    while True:
        try:
            with urllib.request.urlopen('http://127.0.0.1:18067/api/ptp/status', timeout=0.6) as r:
                clock = json.load(r)['status']=='locked' and 'RUNNING' in Path('/alsa-status').read_text()
        except Exception:
            clock = False
        time.sleep(1)


def main(output=None):
    global snapshot
    clips = [load(p) if p.exists() else () for p in (Path('/media')/f'{i}.wav' for i in range(1,4))]
    voices = [Voice() for _ in range(4)]
    tones.control.write_text('[null,null,null,null]')
    Path(SOCKET).unlink(missing_ok=True)
    server = socketserver.UnixStreamServer(SOCKET,Request)
    os.chmod(SOCKET,0o666)
    for func in (server.serve_forever,check):
        threading.Thread(target=func,daemon=True).start()
    old = tones.mute
    steady = tones.render(old,old)
    while True:
        if output is not None:
            output.wait()
        while not commands.empty():
            deadline,cmd,ack = commands.get_nowait()
            try:
                if time.monotonic()>deadline:
                    raise ValueError()
                apply(voices,cmd)
                ack.put(True)
            except Exception:
                ack.put(False)
        levels = json.loads(tones.control.read_text())
        new = [0 if x is None else 10**(x/20) for x in levels]
        block = steady
        if old != new:
            block = tones.render(old,new)
            steady = tones.render(new,new)
            old = new
        if not clock or any(x is not None for x in levels):
            for v in voices:
                v.pending = ()
        pcm = mix(voices,clips,block)
        snapshot = dict(tick=time.monotonic(), tones=levels,
                        lengths=[len(a)/RATE for a in clips],
                        channels=[dict(file=v.file,pos=v.pos/RATE,db=v.db,track=v.track,loop=v.loop,duration=len(v.music)/RATE if v.music is not None else 0) for v in voices])
        (output if output is not None else sys.stdout.buffer).write(pcm)


if __name__=='__main__':
    from pcm import Output
    main(Output())
