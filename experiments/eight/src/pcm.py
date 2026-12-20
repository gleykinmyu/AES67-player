"""ALSA mmap playback with a bounded write-ahead, independent of ring size."""
import ctypes as c
from tones import CHANNELS
import os
import sys
import time

lib = c.CDLL('libasound.so.2')
ptr = c.c_void_p
frames = c.c_ulong
lib.snd_strerror.restype = c.c_char_p
lib.snd_pcm_avail_update.restype = c.c_long
lib.snd_pcm_mmap_writei.restype = c.c_long


def call(name, *args):
    result = getattr(lib, 'snd_pcm_'+name)(*args)
    if result < 0:
        raise RuntimeError(name,lib.snd_strerror(result).decode())
    return result


class Output:
    chunk = 480

    def __init__(self):
        duration_ms = int(os.getenv('QUEUE_MS', '40'))
        if duration_ms not in (20, 40):
            raise ValueError('QUEUE_MS must be 20 or 40')
        self.ring = self.target = duration_ms * 48
        self.dev=dev=ptr()
        call('open',c.byref(dev),b'hw:RAVENNA',0,0)
        hw=ptr()
        call('hw_params_malloc',c.byref(hw))
        try:
            call('hw_params_any',dev,hw)
            call('hw_params_set_access',dev,hw,0) # MMAP_INTERLEAVED
            call('hw_params_set_format',dev,hw,call('format_value',b'S24_3LE'))
            call('hw_params_set_channels',dev,hw,CHANNELS)
            call('hw_params_set_rate',dev,hw,48000,0)
            call('hw_params_set_period_size',dev,hw,frames(48),0)
            call('hw_params_set_buffer_size',dev,hw,frames(self.ring))
            call('hw_params',dev,hw)
        finally:
            lib.snd_pcm_hw_params_free(hw)
        sw=ptr()
        call('sw_params_malloc',c.byref(sw))
        try:
            call('sw_params_current',dev,sw)
            call('sw_params_set_start_threshold',dev,sw,frames(self.target))
            call('sw_params_set_avail_min',dev,sw,frames(48))
            call('sw_params',dev,sw)
        finally:
            lib.snd_pcm_sw_params_free(sw)
        call('prepare',dev)

    def recover(self,err):
        print('PCM underrun or I/O error:',err, file=sys.stderr,flush=True)
        call('recover',self.dev,err,1)

    def wait(self):
        # Wait before rendering so new commands do not sit in a pipe.
        while True:
            avail=lib.snd_pcm_avail_update(self.dev)
            if avail < 0:
                self.recover(avail)
                continue
            excess=self.ring-avail+self.chunk-self.target
            if excess<=0:
                return
            time.sleep(min(excess/48000,0.01))

    def write(self,block):
        assert len(block)==self.chunk*3*CHANNELS
        data=(c.c_char*len(block)).from_buffer(block)
        offset=0
        while offset<self.chunk:
            n=lib.snd_pcm_mmap_writei(self.dev,c.byref(data,offset*3*CHANNELS),frames(self.chunk-offset))
            if n<0:
                self.recover(n)
            elif n==0:
                time.sleep(.001)
            else:
                offset+=n
