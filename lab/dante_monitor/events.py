"""Bounded journal. Times use the caller's monotonic time base in seconds."""

from collections import deque


class Journal:
    def __init__(self):
        self.events = deque(maxlen=128)
        self.total = 0
        self._seen = {}
        self._stale = set()
        self._traffic = {}
        self._paths = {}
        self._subscriptions = {}

    def emit(self, kind: str, device: int, now: float):
        self.total += 1
        self.events.append(dict(seq=self.total, kind=kind, device=device, at=round(now, 3)))

    def forget(self, device):
        """Release per-peer state when the owner retires a numeric ID."""
        self._seen.pop(device, None)
        self._stale.discard(device)
        self._traffic.pop(device, None)
        self._paths.pop(device, None)
        self._subscriptions.pop(device, None)

    def subscriptions(self, device, issues, now):
        previous = self._subscriptions.get(device, {})
        current = {rx: (severity, status) for rx, severity, status in issues}
        for rx in sorted(current.keys() | previous.keys()):
            if current.get(rx) == previous.get(rx):
                continue
            kind = "subscription_issue" if rx in current else "subscription_recovered"
            severity, status = current[rx] if rx in current else previous[rx]
            self.emit(kind, device, now)
            self.events[-1].update(rx=rx, severity=severity, status=status)
        self._subscriptions[device] = current

    def tick(self, now: float):
        for device, last in self._seen.items():
            if now - last >= 5 and device not in self._stale:
                self.emit("stale", device, last + 5)
                self._stale.add(device)

    def observe(self, device: int, row: dict, now: float):
        self.tick(now)
        if device in self._stale:
            self.emit("recovery", device, now)
            self._stale.remove(device)
        self._seen[device] = now
        if row.get("traffic_fresh"):
            traffic = self._traffic.setdefault(device, {})
            for field in ("rx_errors", "tx_errors"):
                count = row.get(field)
                if count is None:
                    continue
                previous = traffic.get(field)
                if count > (previous or 0):
                    self.emit(field, device, now)
                    self.events[-1].update(count=count, delta=None if previous is None else count - previous)
                traffic[field] = count

        previous_paths = self._paths.get(device, {})
        current = {}
        for path in row.get("paths", ()):
            key = (path["index"], path.get("flow"), path.get("interface"))
            late, over = previous_paths.get(key, (None, False))
            if path.get("late_fresh") and path.get("late") is not None:
                # Core suppresses deltas after a reset, an evidence change or a long gap.
                sample = (path.get("late_sequence"), path["late"])
                delta = path.get("late_delta")
                if late is not None and late != sample and delta and delta > 0:
                    self.emit("late_increase", device, now)
                    self.events[-1].update(index=key[0], flow=key[1], delta=delta)
                late = sample
            budget = path.get("budget_ns")
            latency = path.get("latency_us")
            if path.get("latency_fresh") and budget and latency is not None:
                exceeded = latency * 1000 > budget
                if exceeded != over:
                    self.emit("over_budget" if exceeded else "within_budget", device, now)
                    self.events[-1].update(index=key[0], flow=key[1],
                                           latency_us=latency, budget_ns=budget)
                over = exceeded
            current[key] = (late, over)
        self._paths[device] = current
