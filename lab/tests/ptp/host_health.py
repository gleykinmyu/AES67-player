"""Exercise the host check without network sockets or a running ALSA card."""
import io
import sys
from unittest.mock import Mock
sys.path.insert(0,'tools')
from host_health import check

def probe(ptp,pcm,code):
    opener=Mock()
    alsa=Mock()
    alsa.read_text.return_value=pcm
    panel=io.BytesIO(b'html')
    panel.status=code
    opener.open.side_effect=[io.BytesIO(ptp),panel]
    return check('http://127.0.0.1/',opener,alsa)['ready']

locked=b'{"status":"locked"}'
assert probe(locked,'state: RUNNING',200)
assert not probe(locked,'state: OPEN',200)
assert not probe(b'{}','state: RUNNING',200)
assert not probe(locked,'state: RUNNING',503)
assert not probe(b'{"status":"unlocked"}','state: RUNNING',200)
print('PASS host readiness')
