"""Run the foreground watcher against a synthetic pipe, without network or Docker."""
from pathlib import Path
from unittest.mock import patch
import io,json,os,runpy,sys,tempfile
sys.path[:0]=['tests','tools']
from fixture import fixture

with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)
    fixture(root/'input','step')
    class Process:
        def __init__(self,args,**kw):
            if 'stdout' in kw:
                kw['stderr'].write('3 packets dropped by kernel\n')
                self.stdout=io.BytesIO((root/'input').read_bytes())
        def send_signal(self,sig): pass
        def wait(self,timeout): return 0
        def poll(self): return None
    original=Path.read_text
    def read(path,*a,**kw):
        if str(path).startswith('/proc/'):
            return 'RUNNING\n0\n0'
        return original(path,*a,**kw)
    with patch.object(sys,'argv',['watch','1',temp,'--receiver']),patch.object(Path,'read_text',read), \
         patch('subprocess.Popen',Process),patch('subprocess.check_output',return_value=''), \
         patch('urllib.request.urlopen',side_effect=OSError):
        runpy.run_path('tools/watch.py')
    summary=json.loads((root/'summary.json').read_text())
    assert abs(json.loads((root/'metrics.jsonl').read_text())['rate']-1000)<.01
    assert summary['CaptureDrop']==3 and summary['TimestampForwardJump']==1099
    assert (root/'events.jsonl').stat().st_size>0
    assert json.loads((root/'metrics.jsonl').read_text())['packets']==1100
print('PASS watcher synthetic stream, drop stats and event log')
