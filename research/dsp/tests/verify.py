"""Check the archived numerical claims, independent of the chosen desktop."""
import csv,json,sys
from pathlib import Path
base=Path(sys.argv[1] if len(sys.argv)>1 else "results")
def read(name):
    with (base/(name+".csv")).open() as f:
        data=list(csv.DictReader(f))
        assert data and all(None not in r and None not in r.values() for r in data),name
        return data
def clean(data):
    for r in data:
        assert all(int(r[k])==0 for k in ["missing_frames","invalid","write_errors"]),r
def value(r,key):return float(r[key])
clean(read("load"))
assert all(int(r["errors"])==0 for r in read("seek"))
assert len(read("release-bench"))==61
assert all(r["alloc"]==r["free"]==r["mutex"]=="0" for r in read("release-bench"))
assert all(r["invalid_out"]=="0" and abs(value(r,"final")-.1)<.001 for r in read("guard"))
assert all(r["frames"]=="error" for r in read("files") if r["mode"] in {"eio","truncate"})
if (base/"protected-solo.csv").exists():
    for name in ("protected","protected-solo","final"):clean(read(name))
    assert len(read("paced"))==48
    assert all(r["late"]=="0" and r["over_budget"]=="0" for r in read("protected-solo"))
if (base/"isolation.csv").exists():
    assert all(float(r["delta"] or 0)==0 and float(r["silence"] or 0)==0 for r in read("isolation"))
    stress=read("stress")
    assert all(r["delay_first"]==r["delay_last_or_recovery"]=="240" for r in stress if r["test"].startswith("edge"))
    assert max(value(r,"output_db") for r in read("static") if r["mode"]=="P")<=-1
    assert max(value(r,"tp_db") for r in read("truepeak") if r["mode"]=="P")>-1
    assert json.loads((base/"tests.json").read_text())["replacements"]==1000
    assert all(r["late"]=="0" for r in read("load"))
if "--soak" in sys.argv:
    t=read("soak-2")
    assert len(t)==120 and [int(r["seconds"]) for r in t]==list(range(60,7201,60))
    assert float(t[-1]["wall_s"])>=7200 and int(t[-1]["scans"])>=200
    clean(t)
    print("Soak",t[-1])
print("PASS",base)
