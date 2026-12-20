"""Private loopback API behind nginx. Only one status reader per player."""
import asyncio
import contextlib
import json
from pathlib import Path
import secrets
from aiohttp import web, WSMsgType
import library

key = Path('/key').read_bytes().strip()
if len(key) < 16:
    raise RuntimeError('Missing panel key')
clients = set()
routes = web.RouteTableDef()


async def player(cmd):
    if not isinstance(cmd, dict) or cmd.get('op') not in (
            'status','stop','play','gain','music','repeat','panic'):
        raise ValueError()
    data = json.dumps(cmd, allow_nan=False).encode()
    if len(data) >= 512:
        raise ValueError()
    async with asyncio.timeout(2):
        reader, writer = await asyncio.open_unix_connection('/control/player.sock')
        try:
            writer.write(data + b'\n')
            await writer.drain()
            result = json.loads(await reader.readline())
        finally:
            writer.close()
        if result.get('error'):
            raise ValueError()
        return result


@routes.post('/api')
@routes.post('/music')
@routes.post('/upload')
async def http(req):
    if not secrets.compare_digest(req.headers.get('Authorization','').encode(), b'Bearer '+key):
        raise web.HTTPUnauthorized()
    try:
        if req.path == '/music':
            result = await asyncio.to_thread(library.tracks)
        elif req.path == '/upload':
            track = await library.upload(req.content,req.content_length or 0,req.headers.get('X-Title',''))
            return web.json_response({'id':track},status=201)
        else:
            if not 0 < (req.content_length or 0) < 512:
                raise ValueError()
            result = await player(await req.json())
        return web.json_response(result,headers={'Cache-Control':'no-store'})
    except (TypeError, ValueError):
        raise web.HTTPConflict()
    except OSError:
        raise web.HTTPServiceUnavailable()


async def push(ws, data):
    try:
        await asyncio.wait_for(ws.send_json(data),1)
    except (OSError, RuntimeError):
        clients.discard(ws)
        await ws.close()


async def feed():
    previous = None
    while True:
        if clients:
            try:
                status = await player({'op':'status'})
                signature = {k:v for k,v in status.items() if k != 'tick'}
                message = {'state':status}
            except (ValueError,OSError):
                signature = message = {'offline':True}
            if signature != previous:
                await asyncio.gather(*(push(ws,message) for ws in tuple(clients)))
                previous = signature
        else:
            previous = None
        await asyncio.sleep(.1)


@routes.get('/ws')
async def websocket(req):
    if req.headers.get('Origin') != 'http://'+req.host:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(heartbeat=20,max_msg_size=2048,compress=False)
    await ws.prepare(req)
    try:
        auth = await ws.receive_json(timeout=10)
        if not isinstance(auth,dict) or not secrets.compare_digest(str(auth.get('key','')).encode(),key):
            await ws.close(code=1008)
            return ws
        clients.add(ws)
        await ws.send_json({'authenticated':True})
        try:
            await ws.send_json({'state':await player({'op':'status'})})
        except (ValueError,OSError):
            await ws.send_json({'offline':True})
        async for message in ws:
            if message.type != WSMsgType.TEXT:
                break
            obj = message.json()
            if not isinstance(obj,dict) or type(obj.get('id')) != int:
                break
            reply = {'id':obj['id']}
            try:
                reply['state'] = await player(obj.get('cmd'))
            except ValueError:
                reply['error'] = 'Команда не выполнена'
            except OSError:
                reply['offline'] = True
            await ws.send_json(reply)
    except (OSError, ValueError, TypeError):
        pass
    finally:
        clients.discard(ws)
        await ws.close()
    return ws


async def run():
    app = web.Application()
    app.add_routes(routes)
    runner = web.AppRunner(app,access_log=None)
    await runner.setup()
    await web.TCPSite(runner,'127.0.0.1',8067).start()
    proc = await asyncio.create_subprocess_exec('nginx','-g','daemon off;')
    task = asyncio.create_task(feed())
    try:
        await asyncio.wait([task,asyncio.create_task(proc.wait())],return_when=asyncio.FIRST_COMPLETED)
        raise RuntimeError('Control service stopped')
    finally:
        task.cancel()
        if proc.returncode is None:
            proc.terminate()
            await proc.wait()
        await runner.cleanup()


if __name__ == '__main__':
    asyncio.run(run())
