"""Passive PTPv2 Announce statistics for a bounded observation window."""


class Ptp:
    # Same freshness window as lab/scripts/preflight.py. No inference of lock.
    MAX_AGE = 10.0
    LIMIT = 512

    def __init__(self):
        self._seen = {}
        self._last = {}
        self._changes = {}
        self._count = 0
        self._overflow = 0

    def observe(self, data: bytes, now: float):
        if (len(data) < 64 or data[0] & 15 != 11 or data[1] & 15 != 2
                or not 64 <= int.from_bytes(data[2:4], "big") <= len(data)):
            return False
        domain = data[4]
        gm = bytes(data[53:61])
        if not any(gm) or gm == b"\xff" * 8:
            return False
        pair = domain, gm
        if pair not in self._seen and len(self._seen) >= self.LIMIT:
            self._overflow += 1
            return False
        self._count += 1
        self._seen[pair] = now
        # Count changes between consecutive advertisements in the same domain.
        # Competing announcements can alternate without a BMCA election.
        if self._last.get(domain, gm) != gm:
            self._changes[domain] = self._changes.get(domain, 0) + 1
        self._last[domain] = gm
        return True

    def summary(self, now: float) -> dict:
        active = {(d, gm) for (d, gm), t in self._seen.items() if 0 <= now - t < self.MAX_AGE}
        return {
            "announces": self._count,
            "grandmasters": len({gm for _, gm in self._seen}),
            "active_grandmasters": len({gm for _, gm in active}),
            "changes": sum(self._changes.values()),
            "domains": sorted(self._last),
            "fresh_domains": sorted({d for d, _ in active}),
            "fresh": bool(active),
            "overflow": self._overflow,
        }
