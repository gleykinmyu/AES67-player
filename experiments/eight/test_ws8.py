"""Isolated test only. Use with no network, no host devices and empty tmpfs mounts."""
import sys, os, asyncio, threading, time, secrets, wave, struct
from pathlib import Path
assert os.environ['AUDIO_CHANNELS']=='8' and not Path('/dev/snd').exists()
assert not Path('/control/player.sock').exists() and not Path('/key').exists()
sys.path[:0]=['/test/src','/test/admin']
import player, tones, aiohttp
from aiohttp import web
Path('/key').write_text(secrets.token_hex(24))
import server
for i in (1,2,3):
    with wave.open('/media/%s.wav'%i,'wb') as f:
        f.setparams((1,2,48000,0,'NONE','NONE'))
        f.writeframes(struct.pack('<h',4000*i)*48000*5)
class Sink:
    block=None
    def wait(self): time.sleep(.009)
    def write(self,data):
        assert len(data)==480*24
        self.block=data
sink=Sink()
player.check=lambda: None
player.clock=True
threading.Thread(target=player.main,args=(sink,),daemon=True).start()

async def test():
    app=web.Application()
    app.add_routes(server.routes)
    runner=web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner,'127.0.0.1',8067).start()
    feed=asyncio.create_task(server.feed())
    await asyncio.sleep(.2)
    async with aiohttp.ClientSession() as session:
        origin='http://127.0.0.1:8067'
        headers={'Authorization':'Bearer '+server.key.decode(),'X-Title':'test'}
        async with session.post(origin+'/upload',headers=headers,data=bytes(9600)) as r:
            assert r.status==201
        async with session.ws_connect(origin+'/ws',origin=origin) as ws:
            await ws.send_json({'key':server.key.decode()})
            assert (await ws.receive_json(timeout=2))['authenticated']
            assert len((await ws.receive_json(timeout=2))['state']['channels'])==8
            for i in range(1,9):
                await ws.send_json({'id':i,'cmd':dict(op='play',channel=i,file=i%3+1,db=-30)})
            acks=set()
            for _ in range(30):
                event=await ws.receive_json(timeout=2)
                if 'id' in event: acks.add(event['id'])
                elif len(acks)==8 and all(v['file'] for v in event['state']['channels']): break
            else: raise AssertionError('missing broadcast')
            assert all(any(sink.block[i*3::24]+sink.block[i*3+1::24]) for i in range(8))
            await ws.send_json({'id':9,'cmd':{'op':'panic'}})
            for _ in range(20):
                event=await ws.receive_json(timeout=2)
                if 'id' not in event and not any(v['file'] for v in event['state']['channels']): break
            else: raise AssertionError('stop failed')
            assert not any(sink.block)
            print('8 virtual channels: upload, WS, 8 play acknowledgments, async state, panic, silence OK')
    feed.cancel()
    await runner.cleanup()
asyncio.run(test())
