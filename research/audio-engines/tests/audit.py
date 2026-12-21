"""Check exported evidence without access to the lab."""
from pathlib import Path
import csv,json,re
def read(path):return json.loads(path.read_text(encoding="utf8"))
for arch in ("aarch64","x86_64"):
    d=Path("results")/arch
    rows=read(d/"matrix.json")
    assert len(rows)==152
    assert len({(x["engine"],x["id"]) for x in rows})==152
    assert {x["status"] for x in rows} <= {"PASS","FAIL","BLOCKED","NOT TESTED"}
    with (d/"matrix.csv").open(encoding="utf8") as f:
        assert [x["status"] for x in csv.DictReader(f)]==[x["status"] for x in rows]
    for name in ["ma","gst","base"]:
        a=read(d/(name+".json"))
        assert all(a["latency"][key]["n"]==1000 for key in ["start","stop","gain"])
        if name!="base":
            assert a["overload"]>1.9
            assert a["tests"]["T15"]["status"]=="PASS"
            assert a["tests"]["T10"]["status"]=="PASS"
        if arch=="aarch64":
            probe=read(d/("null-"+name+".json"))
            assert probe["status"]=="PASS"
            assert all(int(m)*48==int(b) and int(p)==48 for m,b,p in probe["ms_buffer_period"])
            assert read(d/("control-"+name+".json"))["errors"]==0
    print(arch,len(rows),"records")
for file in Path(".").rglob("*.md"):
    if "work" in file.parts: continue
    for link in re.findall(r"\]\(([^)]+)\)",file.read_text(encoding="utf8")):
        if "://" not in link:assert (file.parent/link).exists(),link
print("OK")
