"""Produce a compact multi-interface CSV, excluding runtime IDs and guest paths."""
from pathlib import Path
import csv,json,sys
out=csv.writer(sys.stdout,lineterminator='\n')
out.writerow('test point n active pps peak_ms gap_ms plus minus missing duplicate late pcm10diff tag drops'.split())
for path in sorted(Path('state/vm/exchange').iterdir()):
    if not path.is_file() or path.name[0] not in 'ABCDE' or '.' in path.name or path.name.endswith('cpu'):
        continue
    for line in path.read_text().splitlines():
        if not line.startswith('{'):
            continue
        r=json.loads(line)
        if 'classes' not in r:
            continue
        c=r['classes']
        name=Path(r['path']).stem
        obs=path.with_suffix('.tcp') if name=='d' else path
        drops='?'
        if obs.exists():
            for record in obs.read_text().splitlines():
                if 'dropped by kernel' in record and (name=='d' or name+'.log:' in record):
                    drops=record.split(':')[-1].split()[0]
        out.writerow([path.name,name,r['packets'],r['active'],r['rate'],r['peak_jitter_ms'],r['max_gap_ms'],
                      *[c.get(k,0) for k in ('TimestampForwardJump','TimestampBackwardJump','PacketLoss','Duplicate','Reordered')],
                      r['other'].get('pcm10_diff',0),'/'.join(r['vid']),drops])
