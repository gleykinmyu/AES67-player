"""Probe offline heartbeat and final capture verdicts."""
import tempfile,json,subprocess,sys
from pathlib import Path

with tempfile.TemporaryDirectory() as temp:
    p=Path(temp)
    row=dict(elapsed=1,packets=1000,active=1000,xruns=0,ptp={'status':'locked'},reader=True,
             ring=True,alsa='RUNNING',rate=1000,pcm10_diff=0,peak_ms=.2,ssrc=1)
    def verdict(**counts):
        (p/'metrics.jsonl').write_text(json.dumps(row)+'\n')
        (p/'summary.json').write_text(json.dumps(counts))
        return json.loads(subprocess.check_output([sys.executable,'tools/report.py',temp,'--tones']))
    assert verdict(TimestampWrap=1)['status']=='PASS'
    assert verdict(TimestampBackwardJump=1)['status']=='FAIL'
    assert verdict(CaptureDrop=2)['status']=='BLOCKED'
    row.update(active=0)
    assert verdict()['status']=='FAIL'
    row.update(packets=0,rate=0)
    assert verdict()['false_healthy']==1
    row.update(reader=False)
    assert verdict()['status']=='BLOCKED'
print('PASS heartbeat, silence, capture confidence')
