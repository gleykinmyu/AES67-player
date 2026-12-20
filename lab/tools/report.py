"""Summarize bounded diagnostic sessions, including silent failures."""
import json,sys
from pathlib import Path
from collections import Counter
p=Path(sys.argv[1])
total=Counter()
bad=[]
sources=set()
masters=set()
for line in (p/'metrics.jsonl').open():
    row=json.loads(line)
    total['seconds']+=row['elapsed']
    total['packets']+=row['packets']
    total['active']+=row['active']
    total['xrun']+=row['xruns'] or 0
    total['xrun_unknown']+=row['xruns'] is None
    total['not_locked']+=row['ptp'].get('status')!='locked'
    total['ring_failure']+=not row.get('ring')
    total['alsa_unavailable']+='RUNNING' not in (row['alsa'] or '')
    total['rate_outside_1pct']+=row['elapsed']>=1 and abs(row['rate']-1000)>10
    total['wall_rate_outside_5pct']+=row['elapsed']>=5 and abs(row.get('wall_rate',1000)-1000)>50
    total['reader_failure']+=not row['reader']
    total['pcm10_diff']+=row['pcm10_diff']
    total['max_jitter_ms']=max(total['max_jitter_ms'],row['peak_ms'])
    if row['ptp'].get('gmid'):
        masters.add(row['ptp']['gmid'])
    if row['ssrc'] is not None:
        sources.add(row['ssrc'])
    if not row['packets']:
        total['empty']+=1
        if row['ptp'].get('status')=='locked' and 'RUNNING' in (row['alsa'] or ''):
            total['false_healthy']+=1
    if row['packets'] and not row['active']:
        total['silent_windows']+=1
result=dict(total)
result.update(grandmasters=len(masters),ssrc=sorted(sources),rtp=json.loads((p/'summary.json').read_text()) if (p/'summary.json').exists() else None)
flags=[key for key in ('xrun','not_locked','empty','alsa_unavailable','rate_outside_1pct','wall_rate_outside_5pct') if total[key]]
if len(masters)>1:
    flags.append('gm_change')
if len(sources)>1:
    flags.append('ssrc_change')
if '--tones' in sys.argv:
    flags.extend(k for k in ('silent_windows','pcm10_diff') if total[k])
unknown=[k for k in ('xrun_unknown','ring_failure','reader_failure') if total[k]]
if not total['seconds'] or result['rtp'] is None:
    unknown.append('incomplete')
for k,n in (result['rtp'] or {}).items():
    if n and k not in ('Continuous','SequenceWrap','TimestampWrap','GapPending'):
        (unknown if k in ('MissingCaptureStats','Incomplete','CaptureDrop') else flags).append(k)
result.update(alerts=flags,uncertain=unknown,status='BLOCKED' if unknown else 'FAIL' if flags else 'PASS')
print(json.dumps(result,indent=2))
