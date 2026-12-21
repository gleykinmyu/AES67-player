"""Summarize measured profiles only, keeping platforms separate."""
from pathlib import Path
import json,csv,sys
from collections import Counter
names=["base","gst","ma","liq"]
titles="""Без файлов
Тишина
Один WAV
Восемь WAV в один поток
16 в 8
Один в 8
Восемь в один
Уровни маршрутов
Музыка и сообщения
Ducking одного пути
Два триггера
EOS сообщения
Плавная замена
Повтор
Случайная позиция 120 мин
Пауза
Громкость
Добавление
Удаление
Смена пути
Конец списка
Повтор списка
Разные форматы
Нет файла
Повреждённый WAV
Обрыв чтения (усечение)
Перезапуск клиента
Обрыв соединения
Отключение мониторинга
Восстановление управления
Мягкий лимитер
LUFS
1000 циклов
Утечки
CPU
Запись tmpfs
XRUN
Перенастройка""".splitlines()
def dump(path,rows):
    with path.open("w",newline="",encoding="utf8") as f:
        w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for row in rows for k in row)),lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
def report(arch):
    folder=Path(arch) if Path(arch).is_dir() else Path("results")/arch
    if not folder.is_dir():raise FileNotFoundError(folder)
    def read(name):
        p=folder/(name+".json")
        return json.loads(p.read_text(encoding="utf8")) if p.exists() else {}
    rows=[];perf=[];formats=[];lat=[]
    for name in names:
        d=read(name)
        if not d:continue
        tests=d["tests"]
        if name=="liq":d["formats"].update(read("liq_formats"))
        extra=read("extra-"+name)
        ct=read("control-"+name)
        for k,v in extra.items():
            if k.startswith("T"):tests[k]=v
        if ct:
            for k in ["T27","T29","T30"]:
                tests[k]=dict(status=ct["status"],type="OFFLINE PCM",detail="UDS datagrams, 600 blocks")
        for k,v in tests.items():
            if k=="T37":v=dict(status="BLOCKED",type="REALTIME ALSA LOOPBACK",detail="no loopback")
            if k=="T28" and ct:v=dict(status="NOT TESTED",detail="no persistent connection")
            if k=="T34" and name!="liq":v=dict(status="NOT TESTED",detail="RSS only")
            rows.append(dict(engine=name,id=k,title=titles[int(k[1:])-1],status=v["status"],type=v.get("type",""),detail=v.get("detail","")))
        perf.extend(dict(engine=name,**p) for p in d["perf"])
        lat.extend(dict(engine=name,event=k,**v) for k,v in d["latency"].items())
        formats.extend(dict(engine=name,file=k,**v) for k,v in d["formats"].items())
        print(arch,name,Counter(x["status"] for x in rows if x["engine"]==name))
    for fn,items in [("matrix",rows),("performance",perf),("formats",formats),("latency",lat)]:
        if items:dump(folder/(fn+".csv"),items)
    (folder/"matrix.json").write_text(json.dumps(rows,ensure_ascii=False,indent=1)+"\n",encoding="utf8")
for arch in sys.argv[1:] or ["aarch64","x86_64"]:report(arch)
