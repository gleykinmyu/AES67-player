from collections import deque
import sqlite3, time, threading, json, io, zipfile, csv, shutil
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Monitor:
    def __init__(self, root):
        self.root = root
        self.lock = threading.RLock()
        self.events = deque(maxlen=10000)
        self.metrics = deque(maxlen=61)
        self.db = sqlite3.connect(
            root / "events.db", check_same_thread=False, isolation_level=None
        )
        self.db.executescript("""
   CREATE TABLE IF NOT EXISTS issues(code TEXT PRIMARY KEY,severity TEXT,first TEXT,last TEXT,count INTEGER,active INTEGER,ack INTEGER,resolved TEXT);
   CREATE TABLE IF NOT EXISTS events(time TEXT,code TEXT,status TEXT);
   PRAGMA max_page_count=12000;
  """)
        self.last = -1e9
        self.after = 0
        self.before = []
        self.stop = threading.Event()
        self.done = False

    def record(self, code, status):
        with self.lock:
            row = (now(), code, status)
            self.events.append(row)
            self.db.execute("insert into events values(?,?,?)", row)
            self.db.execute(
                "delete from events where rowid in (select rowid from events order by rowid desc limit -1 offset 100000) or julianday(time)<julianday('now','-30 days')"
            )

    def flag(self, code, active, severity="error"):
        with self.lock:
            prior = self.db.execute(
                "select active from issues where code=?", (code,)
            ).fetchone()
            if not active and (not prior or not prior[0]):
                return
            ts = now()
            if active:
                if prior and prior[0]:
                    return
                self.db.execute(
                    """insert into issues values(?,?,?,?,1,1,0,null) on conflict(code) do update set last=excluded.last,count=count+1,active=1,ack=0,resolved=null""",
                    (code, severity, ts, ts),
                )
                if time.monotonic() - self.last > 90:
                    self.before = list(self.metrics)
                    self.after = 15
                    self.last = time.monotonic()
            else:
                self.db.execute(
                    "update issues set active=0,resolved=? where code=?", (ts, code)
                )
            self.record(code, "active" if active else "resolved")

    def ack(self, code):
        with self.lock:
            if self.db.execute(
                "update issues set ack=1 where code=? and ack=0", (code,)
            ).rowcount:
                self.record(code, "ack")

    def summary(self):
        with self.lock:
            cursor = self.db.execute("select * from issues order by last desc")
            issues = [
                dict(zip([c[0] for c in cursor.description], row)) for row in cursor
            ]
            flags = [i["severity"] for i in issues if i["active"]]
            severity = next(
                (s for s in ["critical", "error", "warning"] if s in flags),
                "ok" if self.metrics else "unknown",
            )
            return dict(
                health=severity,
                issues=issues,
                hasUnacknowledged=any(not i["ack"] for i in issues),
                last=self.metrics[-1] if self.metrics else None,
                events=list(self.events)[-40:],
            )

    def sample(self, service, brokers=()):
        with self.lock:
            previous = self.metrics[-1] if self.metrics else {}
        data = {"time": now(), "free": shutil.disk_usage(self.root).free}
        try:
            state = service.state()
            data.update(
                {
                    key: state.get(key)
                    for key in (
                        "engine",
                        "frame",
                        "revision",
                        "ptp",
                        "ready",
                        "xruns",
                        "rtp",
                        "packetRate",
                        "rtpGaps",
                        "gmChanges",
                        "rtpTimestamps",
                        "drops",
                        "renderUs",
                        "wakeUs",
                        "degraded",
                        "fallback",
                        "seq",
                    )
                }
            )
            self.flag("ENGINE", False)
            self.flag("OUTPUT", not data["ready"], "critical")
            self.flag("PTP", data["ptp"] not in ("locked", "disabled"), "critical")
            self.flag("FALLBACK", data["fallback"], "warning")
            self.flag("MEDIA", data["degraded"])
            self.flag("CHECKPOINT", state.get("checkpointError", False))
            if "players" in state and data["ptp"] != "disabled":
                self.flag("RTP", data["rtp"] is False, "critical")
                self.flag("RTP_UNKNOWN", data["rtp"] is None, "warning")
                for field, code in (
                    ("rtpGaps", "RTP_SEQUENCE"),
                    ("gmChanges", "PTP_MASTER"),
                    ("rtpTimestamps", "RTP_TIME"),
                ):
                    self.flag(
                        code, (data[field] or 0) > (previous.get(field) or 0), "warning"
                    )
            same = data["engine"] == previous.get("engine")
            self.flag("XRUN", same and data["xruns"] > previous.get("xruns", 0))
            self.flag("CAPTURE", same and data["drops"] > previous.get("drops", 0))
            self.flag(
                "STALL", same and data["frame"] == previous.get("frame"), "critical"
            )
        except Exception:
            self.flag("ENGINE", True, "critical")
        self.flag("MQTT", any(not b.online or b.error for b in brokers), "warning")
        self.flag("SPACE", data["free"] < 128 * 1024**2, "warning")
        with self.lock:
            self.metrics.append(data)
            if self.after:
                self.before.append(data)
                self.after -= 1
                if not self.after:
                    p = self.root / "incident.tmp"
                    p.write_text(json.dumps(self.before))
                    p.replace(self.root / "incident.json")

    def loop(self, service, brokers):
        while not self.stop.is_set():
            try:
                self.sample(service, brokers)
            except (OSError, sqlite3.Error):
                pass
            self.stop.wait(1)

    def archive(self):
        with self.lock:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as z:
                out = io.StringIO()
                w = csv.writer(out)
                w.writerow(["time", "code", "status"])
                w.writerows(self.db.execute("select * from events order by rowid"))
                z.writestr("events.csv", out.getvalue())
                z.writestr("health.json", json.dumps(self.summary()))
                z.writestr("metrics.json", json.dumps(list(self.metrics)))
                if self.before:
                    z.writestr("incident.json", json.dumps(self.before))
            return buf.getvalue()
