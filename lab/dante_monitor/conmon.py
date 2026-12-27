"""Passive clock status. Clock identities stay private to the comparison."""
import re


def pair(identity, domain):
    if not isinstance(identity, str):
        return None
    digits = identity.lower().replace("-", "").replace(":", "")
    if (re.fullmatch("[0-9a-f]{16}", digits) and digits not in ("0"*16, "f"*16)
            and type(domain) is int and 0 <= domain <= 255):
        return digits, domain


def reference(audio):
    if not isinstance(audio, dict):
        return None
    parts = str(audio.get("ptp_reference")).split(":")
    if len(parts) != 3 or parts[0].lower() != "ptp=ieee1588-2008":
        return None
    if not re.fullmatch("[0-9]{1,3}", parts[2]) or str(audio.get("ptp_domain_token")) != parts[2]:
        return None
    return pair(parts[1], int(parts[2]))


class Clocks:
    def __init__(self, journal):
        self.journal = journal
        self.rows = {}
        self.stale = set()

    def forget(self, dev):
        self.rows.pop(dev, None)
        self.stale.discard(dev)

    def tick(self, now):
        for dev, (last, _, _) in self.rows.items():
            if now - last >= 10 and dev not in self.stale:
                self.journal.emit("clock_status_stale", dev, last + 10)
                self.stale.add(dev)

    def observe(self, dev, status, now):
        self.tick(now)
        domain = status.get("extended_ptpv2_domain")
        if domain is None:
            domain = status.get("ptpv2_domain")
        gm = pair(status.get("ptpv2_grandmaster_identity"), domain)
        previous = self.rows.get(dev)
        info = {k: status.get(k) for k in ("preferred_leader", "clock_source", "clock_state",
                                           "servo_state", "synchronization", "mute_state")}
        info["ports"] = [{k: p.get(k) for k in ("ptp_version", "role", "link_down", "user_disabled")}
                         for p in status.get("clock_port_records") or [] if p.get("role")]
        info["domain"] = domain
        info["samples"] = previous[2]["samples"] + 1 if previous else 1
        if not previous:
            self.journal.emit("clock_status_seen", dev, now)
        elif dev in self.stale:
            self.journal.emit("clock_status_recovered", dev, now)
            self.stale.remove(dev)
        if previous and previous[1] and gm and gm != previous[1]:
            self.journal.emit("clock_reference_changed", dev, now)
        if previous and info["ports"] != previous[2]["ports"]:
            self.journal.emit("clock_ports_changed", dev, now)
        self.rows[dev] = now, gm, info

    def summary(self, dev, now):
        if dev not in self.rows:
            return dict(samples=0, fresh=False, age_s=None)
        last, _, info = self.rows[dev]
        return dict(info, fresh=0 <= now-last < 10, age_s=round(now-last, 3))

    def match(self, dev, ref, now):
        if ref and dev in self.rows:
            last, gm, _ = self.rows[dev]
            if gm and 0 <= now-last < 10:
                return ref == gm
