import json
import os
from pathlib import Path
import re


def render(env,root='/config'):
    d=json.loads((Path(root)/'daemon.conf').read_text())
    status=json.loads((Path(root)/'status.json').read_text())
    s=status['sources'][0]
    nic=env['AUDIO_IF']
    if not re.fullmatch('[a-zA-Z][a-zA-Z0-9_.-]{0,14}',nic) or nic in ('lo',env.get('WIFI_IF','wlan0')):
        raise ValueError('invalid audio interface')
    group=env.get('MULTICAST_ADDRESS',s['address'])
    d.update(interface_name=nic,rtp_mcast_base=group,rtp_port=int(env.get('RTP_PORT',5004)),ptp_domain=int(env.get('PTP_DOMAIN',0)))
    s.update(address=group,name=env.get('SOURCE_NAME',s['name']))
    return d,status


if __name__=='__main__':
    for path,data in zip(('daemon.conf','status.json'),render(os.environ)):
        Path(path).write_text(json.dumps(data))
