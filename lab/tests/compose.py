import json
import os
import sys

e=os.environ
services=json.load(sys.stdin)['services']
assert set(services)=={'audio','panel','monitor','gm','rx'}
for name,svc in services.items():
    assert not svc.get('privileged') and svc['cap_drop']==['ALL']
    assert not set(svc.get('cap_add',[]))-{'NET_RAW','NET_BIND_SERVICE'}
    if name in ('gm','rx'):
        assert svc['network_mode']=='none'
    if name in ('audio','monitor'):
        assert svc['network_mode']=='host' and svc['environment']['AUDIO_IF']==e['AUDIO_IF']
assert services['panel']['ports'][0]['host_ip']==e['PANEL_IP']
print('PASS Compose',e['MODE'],e['AUDIO_IF'])
