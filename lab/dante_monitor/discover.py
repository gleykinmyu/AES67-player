import asyncio, socket, json, subprocess, ipaddress, time
from dbus_fast.aio import MessageBus
from dbus_fast.constants import BusType
from netaudio.core import binding as b
from importlib.metadata import version
if version('netaudio') != '0.6.6':
    raise RuntimeError('version')
b.require()
iface = 'eth0.10'
idx = socket.if_nametoindex(iface)

def ip(*args):
    return json.loads(subprocess.check_output(['ip', '-j', '-4', *args]))
link, = ip('addr', 'show', 'dev', iface)
if not {'LOWER_UP', 'MULTICAST'}.issubset(link['flags']):
    raise RuntimeError('interface')
addr, = [x for x in link['addr_info'] if x['scope'] == 'global']
local = addr['local']
net = ipaddress.ip_interface(local + '/' + str(addr['prefixlen'])).network

async def discover():
    bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
    dest = 'org.freedesktop.Avahi'

    async def obj(path, iface):
        xml = await bus.introspect(dest, path)
        return bus.get_proxy_object(dest, path, xml).get_interface(dest + '.' + iface)
    server = await obj('/', 'Server')
    early = []

    def collect(msg):
        if msg.interface == dest + '.ServiceBrowser' and msg.member in ('ItemNew', 'ItemRemove'):
            early.append(msg)
    bus.add_message_handler(collect)
    path = await server.call_service_browser_new(idx, 0, '_netaudio-arc._udp', 'local', 0)
    br = await obj(path, 'ServiceBrowser')
    seen = {}

    def add(i, p, n, t, d, flags):
        if i == idx and p == 0 and (not flags & 8):
            seen[n] = (i, p, n, t, d)

    def drop(i, p, n, t, d, flags):
        seen.pop(n, None)
    br.on_item_new(add)
    br.on_item_remove(drop)
    bus.remove_message_handler(collect)
    for m in early:
        if m.path == path:
            (add if m.member == 'ItemNew' else drop)(*m.body)
    await asyncio.sleep(4)

    async def resolve(a):
        try:
            r = await asyncio.wait_for(server.call_resolve_service(*a, 0, 0), 4)
            if r[0] == idx and r[1] == 0 and (r[6] == 0):
                return (r[2], r[7], r[8], next((bytes(a).decode(errors='ignore').split('=')[-1] for a in r[9] if bytes(a).startswith(b'arcp_vers=')), ''))
        except Exception:
            pass
    rows = await asyncio.gather(*(resolve(a) for a in list(seen.values())))
    await br.call_free()
    bus.disconnect()
    print(json.dumps(dict(discovered=len(rows), resolved=sum((bool(r) for r in rows)))))
    return sorted(set((r for r in rows if r)))

def allowed(host):
    a = ipaddress.ip_address(host)
    if a not in net or a.is_multicast or host == local or (a in (net.broadcast_address, net.network_address)):
        return False
    r, = ip('route', 'get', host, 'from', local)
    return r.get('dev') == iface and (not r.get('gateway'))
