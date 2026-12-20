"""Plot 10-second maxima, preserving the independent origins of the captures."""
import csv
from pathlib import Path
with Path('docs/results/pi-trials.csv').open() as f:
    rows=list(csv.DictReader(f))
print('<svg xmlns="http://www.w3.org/2000/svg" width="940" height="460" viewBox="0 0 940 460" font-family="Arial, sans-serif" fill="#163751" font-size="15">')
print('<rect width="940" height="460" fill="#f8fafc"/><text x="34" y="37" font-size="22" font-weight="bold">Возраст аудио на выходе Pi, мс</text>')
print('<text x="34" y="64">Каждая точка — максимум за 10 секунд. Время отсчитывается от начала каждой записи.</text>')
for g,label,color,x in [('on','С проверками Docker и тестовыми вызовами','#a94112',103),('off','С проверками на хосте','#05746c',595)]:
    print(f'<text x="{x}" y="98" fill="{color}" font-weight="bold">{label}</text>')
def pos(v):return 352-(v-1)*158
for value in [1,1.25,1.5,1.75,2,2.25]:
    y=pos(value)
    c='#c23029' if value==2 else '#c6d3db'
    print(f'<path d="M92 {y}h804" stroke="{c}" stroke-dasharray="4 3"/><text x="76" y="{y+5}" text-anchor="end">{str(value).replace(".",",")}</text>')
for g,color,x in [('on','#a94112',103),('off','#05746c',595)]:
    points=[]
    for row in rows:
        if row['docker_exec']!=g:continue
        px=x+int(row['start_s'])*.97
        py=pos(float(row['max_ms']))
        points.append(f'{px:.1f},{py:.1f}')
        print(f'<circle cx="{px}" cy="{py}" r="3" fill="{color}"/>')
        if int(row['start_s'])%60==0:
            print(f'<text x="{px}" y="378" text-anchor="middle">{int(row["start_s"])//60}</text>')
    print(f'<polyline points="{" ".join(points)}" fill="none" stroke="{color}" stroke-width="1.5"/>')
print('<path d="M578 116v254" stroke="#7993a6"/><text x="884" y="379">мин</text>')
print('<text x="34" y="416">Красная линия — предел Radius, 2 мс. Программный захват на Pi не включает доставку до DSP.</text>')
print('<text x="34" y="439">В первом прогоне меняли частоту CPU и запускали дополнительные команды. Последнее окно неполное.</text></svg>')
