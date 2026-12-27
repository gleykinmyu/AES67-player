"""Single-writer reconciliation for successive read-only inventory snapshots."""


def routes(item):
    return ([tuple(rx.get(k) for k in ("number", "tx_device_name", "tx_channel_name",
                                        "subscription_status_code", "rx_status_code"))
             for rx in item["rx"]],
            [(f["flow_number"], f["receiver_channel_numbers_by_flow_channel"],
              f["interface_endpoints"], f["external_identity"]) for f in item["flows"]])


class InventoryState:
    def __init__(self, journal):
        self.journal = journal
        self.devices = {}
        self.numbers = {}
        self.stale = set()
        self.cycles = 0
        self.failed = 0

    def update(self, snapshot, now):
        self.cycles += 1
        if snapshot is None:
            self.failed += 1
            self.journal.emit("scan_failed", 0, now)
            snapshot = {}
        for host in self.devices.keys() - snapshot.keys():
            if host not in self.stale:
                self.journal.emit("inventory_missing", self.numbers[host], now)
                self.stale.add(host)
        for host, (name, item) in snapshot.items():
            num = self.numbers.setdefault(host, len(self.numbers) + 1)
            if item["errors"]:
                if host not in self.stale:
                    self.journal.emit("inventory_partial", num, now)
                self.stale.add(host)
                self.devices.setdefault(host, (name, item))
                continue
            if host in self.stale:
                self.journal.emit("inventory_recovered", num, now)
                self.stale.remove(host)
            if host not in self.devices:
                self.journal.emit("device_seen", num, now)
            else:
                old_name, prev = self.devices[host]
                if name != old_name:
                    self.journal.emit("device_name_changed", num, now)
                if not prev["errors"] and routes(prev) != routes(item):
                    self.journal.emit("routes_changed", num, now)
            self.devices[host] = (name, item)


class Sessions:
    def __init__(self, journal, ttl=45):
        self.journal = journal
        self.ttl = ttl
        self.active = {}
        self.seen = {}

    def observe(self, row, now):
        key = (str(row["source_ipv4"]) + "/" + row["session_id"])
        old = self.active.get(key)
        if row["delete"] and (not old or old["message_hash"] != row["message_hash"]):
            return False
        if row["delete"] or not row["routable"]:
            if old:
                self.remove(key, "sap_removed", now)
        else:
            if old != row:
                self.journal.emit("sap_changed" if old else "sap_seen", 0, now)
            self.seen[key] = now
            self.active[key] = row
        return True

    def remove(self, key, kind, now):
        del self.active[key], self.seen[key]
        self.journal.emit(kind, 0, now)

    def tick(self, now):
        for key, last in list(self.seen.items()):
            if now - last >= self.ttl:
                self.remove(key, "sap_expired", now)
