"""Regressions on the complete unpatched clock run, including forced failures."""
from pathlib import Path
import csv
rows={}
for version in ('20','25'):
    with Path('state/research/clock'+version+'-long.csv').open() as f:
        rows[version]=list(csv.DictReader(f))
assert rows['20']==rows['25']
data=rows['20']
assert len(data)==87
assert [int(r['timestamp_wraps']) for r in data if r['scenario']=='ideal_full']==[0,0,0,2,6,28]
assert len([r for r in data if r['scenario']=='feedback' and r['forward']==r['backward']=='0'])==13
for r in data:
    k=r['scenario']
    events=int(r['forward']),int(r['backward'])
    if k=='periodic':
        assert events==(120,119)
    elif k=='jitter':
        assert events==(0,0)
    elif k=='skip':
        assert int(r['max_delta'])==48*(int(r['parameter'])+1)
    elif k=='correction':
        assert int(r['min_delta'])==48*(1+int(r['parameter']))
    elif k.startswith('fraction'):
        assert int(r['max_delta'])==-100000000
    elif k.startswith('window_'):
        assert int(r['max_delta'])<=96 and int(r['min_delta'])>=0
print('PASS clocks, residual carry, scheduled delay, recovery inputs')
