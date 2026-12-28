"""Read-only ConMon helpers for NetAudio 0.6.6. No external command inputs."""

import struct
import metadata
from collections import Counter


CLOCK = "refresh_clock_status"
LINK = "probe_interface_status"
STATS = "probe_interface_statistics"
READS = {
    LINK: struct.pack("!HI", 0x13, 100) + bytes(8),
    STATS: struct.pack("!H", 0x41) + bytes(6),
    "probe_sample_rate": struct.pack("!HI", 0x81, 100) + bytes(8),
    "probe_encoding": struct.pack("!HI", 0x83, 100) + bytes(8),
    "probe_aes67": struct.pack("!HI", 0x1006, 100) + bytes(4),
    CLOCK: struct.pack("!HI", 0x21, 100) + bytes(60),
}
STATUS = {0x11: "interface_status", 0x40: "interface_statistics_status",
          0x80: "sample_rate_status", 0x82: "encoding_status", 0x1007: "aes67_status"}


class _Peer:
    def __init__(self, name, now):
        self.name = name
        self.due = {kind: now + i * .4 for i, kind in enumerate(READS)}
        self.due[CLOCK] = now + 5
        self.sent = Counter()
        self.errors = 0
        self.last_query = None
        self.samples = 0
        self.mode = "unknown"
        self.misses = 0
        self.fields = {}
        self.seen = {}
        self.identity = None


class Poller:
    def __init__(self, local, mac, allowed, binding, sock, journal):
        self.local, self.mac, self.allowed = local, mac, allowed
        self.binding, self.sock, self.journal = binding, sock, journal
        self.peers = {}
        self.mid = 4000

    def forget(self, dev):
        self.peers.pop(dev, None)

    def mode(self, dev):
        return self.peers[dev].mode if dev in self.peers else "unknown"

    def identify(self, dev, identifier, now):
        peer = self.peers.get(dev)
        if not peer or peer.identity is not None:
            return
        # Same EUI-64 conversion as NetAudio canonical_device_mac.
        peer.identity = (identifier[:6] + identifier[10:]
                         if len(identifier) == 16 and identifier[6:10] == "fffe" else identifier)
        peer.due["make_model"] = now
        peer.due["dante_model"] = now + .45

    def _send(self, host, kind):
        tail = READS[kind]
        self.mid = self.mid % 65535 + 1
        spec = dict(command=kind, message_id=self.mid, host_mac=self.mac)
        if kind == CLOCK:
            spec["control_profile"] = 0x073a
        packet = self.binding.build_command(spec)
        # Reject any difference from the verified read-only wire format,
        # including changes to control masks, port tables or envelope.
        expected = (struct.pack("!HHH", 0xffff, 26 + len(tail), self.mid)
                    + bytes(2) + bytes.fromhex(self.mac.replace(":", "")) + bytes(2)
                    + b"Audinate\x07\x3a" + tail)
        if packet != expected:
            raise ValueError("Unexpected ConMon read format")
        if self.sock.getsockname()[0] != self.local or not self.allowed(host):
            raise ValueError("Unexpected route")
        self.sock.sendto(packet, (host, 8700))

    def tick(self, now, state, clocks):
        for host, (name, _) in state.devices.items():
            dev = state.numbers[host]
            if host in state.stale:
                self.forget(dev)
                continue
            if dev not in self.peers or self.peers[dev].name != name:
                self.peers[dev] = _Peer(name, now)
            peer = self.peers[dev]
            status = clocks.summary(dev, now)
            age = status["age_s"]
            if status["samples"] != peer.samples and age is not None:
                peer.samples = status["samples"]
                # Responses have no request correlation. Infer the mode from time.
                recent = peer.last_query is not None and 0 <= now-age-peer.last_query <= 3
                peer.mode = "query" if recent else "passive"
                peer.misses = 0
                if recent:
                    peer.due[CLOCK] = peer.last_query + 9
            for kind, deadline in tuple(peer.due.items()):
                if now < deadline:
                    continue
                if kind in ("make_model", "dante_model"):
                    keys = ("manufacturer", "model") if kind == "make_model" else ("platform",)
                    if all(peer.fields.get(key) for key in keys):
                        del peer.due[kind]
                        continue
                if kind == CLOCK:
                    if status["fresh"] and (peer.mode != "query" or age < 8.5):
                        continue
                    peer.due[kind] = now + min(120, 10 * 2 ** min(peer.misses, 4))
                    peer.misses += 1
                elif kind in (LINK, STATS):
                    peer.due[kind] = now + 30
                else:
                    del peer.due[kind]
                try:
                    if kind in ("make_model", "dante_model"):
                        packet = metadata.request(self.binding, kind, peer.identity, self.mid)
                        if self.sock.getsockname()[0] != self.local or not self.allowed(host):
                            raise ValueError("Unexpected route")
                        self.sock.sendto(packet, (host, 8700))
                    else:
                        self._send(host, kind)
                except Exception:
                    peer.errors += 1
                    self.journal.emit("poll_failed", dev, now)
                else:
                    peer.sent[kind] += 1
                    if kind in ("make_model", "dante_model") and peer.sent[kind] < 2:
                        peer.due[kind] = now + 6
                    if kind == CLOCK:
                        peer.last_query = now
                break

    def observe(self, dev, data, now):
        kind = STATUS.get(int.from_bytes(data[26:28], "big"))
        peer = self.peers.get(dev)
        if peer and data[26:28] in (b"\x00\xc0", b"\x00\x60"):
            fields = metadata.decode(self.binding, data)
            peer.fields.update(fields)
            return bool(fields)
        if not kind or not peer:
            return False
        try:
            row = self.binding.parse_response(kind, data)
            if kind == "interface_statistics_status":
                records = [g["selected_stats"] for g in row["interface_groups"]]
                if not records or not all(records):
                    return False
                def total(flag, key):
                    if row[flag]:
                        return sum(record[key] for record in records)
                fields = dict(rx_errors=total("errors_supported", "cumulative_receive_errors"),
                              tx_errors=total("errors_supported", "cumulative_transmit_errors"),
                              rx_bps=total("utilization_supported", "receive_bits_per_second"),
                              tx_bps=total("utilization_supported", "transmit_bits_per_second"))
            elif kind == "interface_status":
                fields = dict(speed_mbps=row["link_speed_mbps"])
            elif kind == "aes67_status":
                fields = dict(aes67=row["aes67_current"])
            else:
                fields = {"rate" if kind == "sample_rate_status" else "bits": row["current_value"]}
        except Exception:
            self.journal.emit("poll_parse_error", dev, now)
            return False
        peer.fields.update(fields)
        peer.seen[kind] = now
        return True

    def summary(self, dev, now):
        peer = self.peers.get(dev)
        out = dict.fromkeys(("speed_mbps", "rx_errors", "tx_errors", "rx_bps", "tx_bps",
                             "rate", "bits", "aes67"))
        out.update(requests=0, clock_requests=0, request_errors=0, capabilities={})
        if peer:
            out.update(peer.fields)
            out.update(requests=sum(peer.sent.values()), clock_requests=peer.sent[CLOCK],
                       request_errors=peer.errors,
                       capabilities={k: k in peer.seen for k in STATUS.values()})
            out["capabilities"]["clock_status"] = peer.samples > 0
            if now - peer.seen.get("interface_status", -100) >= 60:
                out["speed_mbps"] = None
            if now - peer.seen.get("interface_statistics_status", -100) >= 60:
                out.update(rx_errors=None, tx_errors=None, rx_bps=None, tx_bps=None)
        return out
