import asyncio
from pathlib import Path
import os
import secrets
import shutil
import threading
from urllib.parse import unquote

root = Path('/music')
lock = threading.Lock()
limit = 48000*2*60*30


def tracks():
    return [dict(id=p.name[:16], name=p.stem[17:], duration=p.stat().st_size/96000)
            for p in sorted(root.glob('????????????????_*.pcm'))]


async def upload(stream, size, title):
    if not 9600 <= size <= limit or size%2 or not lock.acquire(False):
        raise ValueError()
    ident = secrets.token_hex(8)
    tmp = root / (ident+'.part')
    try:
        if shutil.disk_usage(root).free < size+2**30 or len(tracks())>=100:
            raise ValueError()
        name = ''.join(c for c in unquote(title) if c.isprintable() and c not in '/\\').strip()[:54]
        path = root / (ident+'_'+(name or 'Музыка')+'.pcm')
        with tmp.open('xb') as f:
            while size:
                chunk = await stream.read(min(size,131072))
                if not chunk:
                    raise ValueError()
                await asyncio.to_thread(f.write,chunk)
                size-=len(chunk)
        os.replace(tmp,path)
        return ident
    finally:
        tmp.unlink(missing_ok=True)
        lock.release()
