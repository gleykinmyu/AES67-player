from settings import config,read

import os

if os.getenv('A67_MODE'):
    raise SystemExit('Set MODE in .env and unset A67_MODE for hardware')
d=config()
local=read('.env')
for key in ['MODE','PARENT_IF','AUDIO_CIDR','RECEIVER_IP']+(['CONTROL_CIDR','CONTROL_PEER'] if d['CONTROL_IF'] else []):
    if key not in local or d[key].startswith(('192.0.2.','198.51.100.','203.0.113.')):
        raise SystemExit('Replace documentation settings: '+key)
