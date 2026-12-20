"""Generate the RX interval plot from anonymized aggregates."""
import csv
from pathlib import Path
path=Path('docs/results')
with (path/'packets.csv').open() as f:
    rows=[r for r in csv.DictReader(f) if r['point']=='rx']
print('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 370" font-family="sans-serif" fill="#163751" font-size="14">')
print('<rect width="760" height="370" fill="#f7fafc"/><text x="24" y="30" font-size="19">Интервалы прихода RTP на RX, мс</text>')
print('<text x="24" y="56" fill="#08786f">Столбец — максимальная пауза</text><text x="355" y="56" fill="#b64310">Точка — пик сглаженного джиттера</text>')
for i in range(0,17,2):
    x=115+i*35
    print(f'<path d="M{x} 82v222" stroke="#cfdae2"/><text x="{x}" y="78" text-anchor="middle">{i}</text>')
for i,r in enumerate(rows):
    y=101+32*i
    w=float(r['gap_ms'])*35
    x=115+float(r['peak_ms'])*35
    print(f'<text x="24" y="{y+5}">{r["test"]}</text><rect x="115" y="{y-7}" width="{w}" height="14" fill="#08786f"/><circle cx="{x}" cy="{y}" r="5" stroke="white" fill="#b64310"/><text x="{123+w}" y="{y+5}">{r["gap_ms"]}</text>')
print('<text x="24" y="330">A25 — нестабильное ядро гостя. E20 — внесённые потери. Остальные — короткие окна.</text>')
print('<text x="24" y="352">Время захвата в ВМ не измеряет задержку воспроизведения на DSP.</text></svg>')
