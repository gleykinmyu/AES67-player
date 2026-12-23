from collections import deque
import sqlite3, time, threading, json, io, zipfile, csv, shutil
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Monitor:
    def __init__(self, root):
        self.root = root
        self.lock = threading.RLock()
        self.events = deque(maxlen=10000)
        self.metrics = deque(maxlen=61)
        self.last = -1e9
        self.after = 0
        self.before = []
        self.stop = threading.Event()
        self.done = False
        self.db = None
        self._issues = {}
        self._dirty = set()
        self._pending = deque(maxlen=self.events.maxlen)
        self._incident_pending = False
        self._flush()

    def _open(self):
        db = sqlite3.connect(
            self.root / "events.db",
            timeout=0.05,
            check_same_thread=False,
            isolation_level=None,
        )
        try:
            db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS issues(code TEXT PRIMARY KEY,severity TEXT,first TEXT,last TEXT,count INTEGER,active INTEGER,ack INTEGER,resolved TEXT);
                CREATE TABLE IF NOT EXISTS events(time TEXT,code TEXT,status TEXT);
                COMMIT;
                PRAGMA max_page_count=12000;
            """)
            cursor = db.execute("select * from issues")
            columns = [c[0] for c in cursor.description]
            for row in cursor:
                self._issues.setdefault(row[0], dict(zip(columns, row)))
        except Exception:
            db.close()
            raise
        self.db = db

    def _append(self, code, status):
        row = (now(), code, status)
        self.events.append(row)
        self._pending.append(row)

    def _change(self, code, active, severity):
        prior = self._issues.get(code)
        if bool(prior and prior["active"]) == bool(active):
            return False
        ts = now()
        if active:
            self._issues[code] = dict(
                code=code,
                severity=severity,
                first=prior["first"] if prior else ts,
                last=ts,
                count=prior["count"] + 1 if prior else 1,
                active=1,
                ack=0,
                resolved=None,
            )
        else:
            prior.update(active=0, resolved=ts)
        self._dirty.add(code)
        self._append(code, "active" if active else "resolved")
        return True

    def _flush(self):
        # A logging failure must never change the result of an already-applied command.
        try:
            if self.db is None:
                self._open()
            if not self._pending:
                return
            issue = self._issues.get("DIAGNOSTICS_WRITE")
            recovery = now() if issue and issue["active"] else None
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                self.db.executemany(
                    """insert or replace into issues values(
                    :code,:severity,:first,:last,:count,:active,:ack,:resolved)""",
                    [self._issues[k] for k in self._dirty],
                )
                self.db.executemany("insert into events values(?,?,?)", self._pending)
                if recovery:
                    self.db.execute(
                        "update issues set active=0,resolved=? where code='DIAGNOSTICS_WRITE'",
                        (recovery,),
                    )
                    self.db.execute(
                        "insert into events values(?,'DIAGNOSTICS_WRITE','resolved')",
                        (recovery,),
                    )
                self.db.execute(
                    "delete from events where rowid in (select rowid from events order by rowid desc limit -1 offset 100000) or julianday(time)<julianday('now','-30 days')"
                )
            self._pending.clear()
            self._dirty.clear()
            if recovery:
                issue.update(active=0, resolved=recovery)
                self.events.append((recovery, "DIAGNOSTICS_WRITE", "resolved"))
        except (sqlite3.Error, OSError):
            self._change("DIAGNOSTICS_WRITE", True, "error")

    def record(self, code, status):
        with self.lock:
            self._append(code, status)
            self._flush()

    def flag(self, code, active, severity="error"):
        with self.lock:
            if not self._change(code, active, severity):
                return
            if active and time.monotonic() - self.last > 90:
                self.before = list(self.metrics)
                self.after = 15
                self.last = time.monotonic()
            self._flush()

    def ack(self, code):
        with self.lock:
            issue = self._issues.get(code)
            if issue and not issue["ack"]:
                issue["ack"] = 1
                self._dirty.add(code)
                self.record(code, "ack")

    def summary(self):
        with self.lock:
            issues = sorted(
                (dict(i) for i in self._issues.values()),
                key=lambda i: i["last"],
                reverse=True,
            )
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
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            free = None
        data = {"time": now(), "free": free}
        self.flag("STORAGE_STATUS", free is None)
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
        if free is not None:
            self.flag("SPACE", free < 128 * 1024**2, "warning")
        with self.lock:
            self.metrics.append(data)
            if self.after:
                self.before.append(data)
                self.after -= 1
                self._incident_pending = not self.after
            if self._incident_pending:
                p = self.root / "incident.tmp"
                try:
                    p.write_text(json.dumps(self.before))
                    p.replace(self.root / "incident.json")
                    self._incident_pending = False
                except OSError:
                    self._change("DIAGNOSTICS_INCIDENT", True, "error")
                else:
                    self._change("DIAGNOSTICS_INCIDENT", False, "error")
            self._flush()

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
                if self.db is None:
                    w.writerows(self.events)
                else:
                    try:
                        rows = self.db.execute(
                            "select * from events order by rowid"
                        ).fetchall()
                    except sqlite3.Error:
                        self._change("DIAGNOSTICS_WRITE", True, "error")
                        w.writerows(self.events)
                    else:
                        w.writerows(rows)
                        w.writerows(self._pending)
                z.writestr("events.csv", out.getvalue())
                z.writestr("health.json", json.dumps(self.summary()))
                z.writestr("metrics.json", json.dumps(list(self.metrics)))
                if self.before:
                    z.writestr("incident.json", json.dumps(self.before))
            return buf.getvalue()
