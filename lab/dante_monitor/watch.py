"""Bounded read-only snapshot. Output never contains peer names or addresses."""
import asyncio
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
import select
import socket
import struct
import subprocess
import time

from netaudio.core import _protocols as proto
from netaudio.core import binding
from conmon import Clocks, reference
from discover import allowed, discover, idx, iface, local
from inventory import inventory
from cycles import InventoryState, Sessions
from events import Journal
from ptp import Ptp


def listen(stack, group, port):
    s = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.IPPROTO_IP, 49, 0)  # Linux IP_MULTICAST_ALL
    s.setsockopt(socket.IPPROTO_IP, 8, 1)   # IP_PKTINFO
    s.bind((group, port))
    mreq = struct.pack("=4s4si", socket.inet_aton(group), socket.inet_aton(local), idx)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
    return s


def counters():
    base = Path("/sys/class/net") / iface / "statistics"
    return {k: int((base / k).read_text()) for k in
            ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped")}


def sap_rejection(data, error):
    if error == "bad_sdp":
        return "sdp_parse"
    if len(data) < 8 or data[0] >> 5 != 1:
        return "header"
    if data[0] & 0x13:
        return "unsupported_flags"
    if not any(data[2:4]):
        return "zero_hash"
    if not any(data[4:8]):
        return "zero_origin"
    if not data[8 + 4 * data[1]:].startswith(b"application/sdp\0"):
        return "payload_type"
    return "payload"


def report(ask, devices, sessions, stale, clocks, elapsed):
    names = defaultdict(list)
    for n, (host, (name, item)) in enumerate(devices.items(), 1):
        if host in stale:
            continue
        for tx in item["tx"]:
            if name and tx.get("name"):
                names[name, tx["name"]].append((n, tx["number"]))
    for n, (host, (_, item)) in enumerate(devices.items(), 1):
        if host in stale:
            print(json.dumps(dict(device=n, inventory="stale")))
            continue
        statuses, assigned, table, faults = Counter(), [], [], []
        for rx in item["rx"]:
            code = rx["subscription_status_code"]
            status = ask("status", code=code, rx=rx["rx_status_code"])["status"]
            statuses[status["status"] or str(code)] += 1
            if status["severity"] not in ("ok", "none"):
                faults.append([rx["number"], status["severity"], status["status"]])
            if code or rx.get("tx_device_name") or rx.get("tx_channel_name"):
                tx = names.get((rx.get("tx_device_name"), rx.get("tx_channel_name")), [])
                assigned.append([rx["number"], code, tx[0] if len(tx) == 1 else None])
        for row in item["flows"]:
            identity = row.get("external_identity") or {}
            match = ask("match", flows=sessions, source=identity.get("source_ipv4"),
                        session=identity.get("session_id"), endpoints=row["interface_endpoints"])
            key = str(identity.get("source_ipv4")) + "/" + str(match["session_id"])
            candidate = sessions.get(key) if match["basis"] else None
            slots = row["receiver_channel_numbers_by_flow_channel"]
            endpoint_ok = slots_ok = None
            if candidate:
                endpoints = {(ep["ipv4_address"], ep["udp_port"]) for ep in row["interface_endpoints"]
                             if ep["ipv4_address"] and ep["udp_port"]}
                if endpoints:
                    endpoint_ok = any((d["address"], d["port"]) in endpoints
                                      for d in (candidate["primary_destination"],
                                                candidate["secondary_destination"]) if d)
                if slots and candidate["channel_count"]:
                    connected = {rx["number"] for rx in item["rx"] if rx["subscription_status_code"] == 14}
                    slots_ok = (len(slots) == candidate["channel_count"]
                                and len({n for group in slots for n in group}) == sum(map(len, slots))
                                and all(group and set(group) <= connected for group in slots))
            confirmed = endpoint_ok and slots_ok and candidate["sample_rate"] == row["sample_rate"]
            table.append(dict(flow=row["flow_number"], slots=slots,
                              clock_match=clocks.match(n, candidate.get("clock_ref"), elapsed) if confirmed else None,
                              endpoint_ok=endpoint_ok, manual_slots_ok=slots_ok,
                              sap=list(sessions).index(key)+1 if confirmed else None,
                              basis=match["basis"], rate=row["sample_rate"]))
        print(json.dumps(dict(device=n, tx=len(item["tx"]), rx=len(item["rx"]),
                              statuses=statuses, subscriptions=assigned, flows=table,
                              errors=item["errors"], subscription_issues=faults)))


def scan():
    rows = asyncio.run(asyncio.wait_for(discover(), 14))
    snapshot = {}
    for name, host, port, ver in rows:
        if host not in snapshot and allowed(host):
            snapshot[host] = (name, inventory(local, host, port, ver))
    return snapshot


def rss(pid):
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1])


def run(binary, duration=90, fds=()):
    with ExitStack() as stack:
        worker = stack.enter_context(subprocess.Popen(
            [binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, pass_fds=fds))

        def ask(kind, **args):
            print(json.dumps(dict(kind=kind, **args)), file=worker.stdin, flush=True)
            return json.loads(worker.stdout.readline())

        if not ask("refresh").get("ok"):
            raise RuntimeError("worker")
        journal, ptp = Journal(), Ptp()
        clocks = Clocks(journal)
        state, sap = InventoryState(journal), Sessions(journal)
        try:
            initial = scan()
        except Exception:
            initial = None
        state.update(initial, 0)
        devices, sessions, ids = state.devices, sap.active, {}
        executor = stack.enter_context(ThreadPoolExecutor(max_workers=1))
        pending = None
        next_scan, next_sample = 30, 0
        counts = Counter()
        warnings = defaultdict(set)
        peaks = defaultdict(dict)
        sockets = {listen(stack, proto.SAP_MULTICAST_ADDRESS, 9875): "sap",
                   listen(stack, proto.MULTICAST_GROUP_HEARTBEAT, 8708): "heartbeat"}
        try:
            sockets[listen(stack, proto.MULTICAST_GROUP_CONTROL_MONITORING, 8702)] = "conmon"
        except OSError as exc:
            print(json.dumps(dict(conmon_unavailable=exc.errno)), flush=True)
        ptp_errno = None
        try:
            sockets[listen(stack, "224.0.1.129", 320)] = "ptp"
        except OSError as exc:
            ptp_errno = exc.errno
            print(json.dumps(dict(ptp_unavailable=ptp_errno)), flush=True)
        baseline = counters()
        start = time.monotonic()
        while time.monotonic() - start < duration:
            now = time.monotonic() - start
            journal.tick(now)
            clocks.tick(now)
            sap.tick(now)
            if pending is not None and pending.done():
                state.update(None if pending.exception() else pending.result(), now)
                pending = None
            if pending is None and next_scan <= now < duration - 15:
                pending = executor.submit(scan)
                next_scan = now + 30
            if now >= next_sample:
                print(json.dumps(dict(t=round(now, 1), scans=state.cycles, rss_kib=[rss("self"), rss(worker.pid)],
                                      events=journal.total, heartbeat=counts["heartbeat"],
                                      clocks={n:clocks.summary(n,now) for n in state.numbers.values()})), flush=True)
                next_sample = now + 15
            for sock in select.select(list(sockets), [], [], 0.25)[0]:
                data, anc, flags, (host, _) = sock.recvmsg(65535, 128)
                if flags or not any(l == socket.IPPROTO_IP and t == 8 and
                                    struct.unpack_from("=i", v)[0] == idx for l, t, v in anc):
                    counts["rejected"] += 1
                    continue
                kind = sockets[sock]
                now = time.monotonic() - start
                if kind == "ptp":
                    ptp.observe(data, now)
                    continue
                if kind == "conmon":
                    if host not in devices or data[26:28] != b"\x00\x20":
                        continue
                    try:
                        status = binding.parse_response("ptp_clock_status", data)
                    except Exception:
                        counts["clock_parse_error"] += 1
                        continue
                    if status and status.get("status_supported"):
                        clocks.observe(state.numbers[host], status, now)
                        counts["clock_status"] += 1
                    else:
                        counts["clock_unsupported"] += 1
                    continue
                if kind == "heartbeat" and host not in devices:
                    counts["unresolved_peer"] += 1
                    continue
                top = devices[host][1]["topology"] if kind == "heartbeat" and host not in state.stale else None
                result = ask(kind, hex=data.hex(), source=host, topology=top)
                if not result["ok"]:
                    reason = sap_rejection(data, result["error"]) if kind == "sap" else "parse"
                    counts[kind + "_ignored_" + reason] += 1
                    continue
                counts[kind] += 1
                if kind == "sap":
                    try:
                        raw = binding.parse_response("sap", data)
                        audio = binding.parse_response("sdp", raw["raw_sdp"].encode())["routable_audio"]
                        result["clock_ref"] = reference(audio)
                    except Exception:
                        counts["clock_ref_parse_error"] += 1
                        result["clock_ref"] = None
                    if not sap.observe(result, now):
                        counts["unmatched_delete"] += 1
                    continue
                dev = state.numbers[host]
                for old in list(ids):
                    if ids[old] == dev and old != result["id"]:
                        del ids[old]
                        journal.forget(dev)
                        clocks.forget(dev)
                        journal.emit("identity_changed", dev, now)
                        peaks.pop(dev, None)
                        warnings.pop(dev, None)
                journal.observe(dev, result, now)
                ids[result["id"]] = dev
                for field in ("rx_errors", "tx_errors"):
                    if result["traffic_fresh"] and result[field]:
                        warnings[dev].add(field)
                for path in result["paths"]:
                    if path["late_fresh"] and (path["late_increase"] or 0) > 0:
                        warnings[dev].add("late_increase")
                    if path["latency_fresh"] and path["latency_us"] is not None:
                        key = (path["index"], path["flow"])
                        value = path["latency_us"]
                        seq = path["latency_sequence"]
                        prev = peaks[dev].get(key)
                        if prev is None:
                            peaks[dev][key] = (value, value, 1, seq)
                        elif prev[3] != seq:
                            peaks[dev][key] = (min(prev[0], value), max(prev[1], value), prev[2]+1, seq)
                        if path["budget_ns"] and path["latency_us"] * 1000 > path["budget_ns"]:
                            warnings[dev].add("over_budget")
        elapsed = time.monotonic() - start
        journal.tick(elapsed)
        clocks.tick(elapsed)
        sap.tick(elapsed)
        print(json.dumps(dict(scans=state.cycles, failed=state.failed, pending=pending is not None,
                              ptp=ptp.summary(elapsed) if ptp_errno is None else None,
                              clocks={n:clocks.summary(n,elapsed) for n in state.numbers.values()},
                              events=journal.total, journal=list(journal.events))))
        diff = {k: v - baseline[k] for k, v in counters().items()}
        print(json.dumps(dict(seconds=round(time.monotonic()-start, 2), counts=counts,
                              interface_delta=diff, stale_inventory=len(state.stale),
                              missing_heartbeat=sorted(set(range(1,len(devices)+1))-set(ids.values())))))
        for row in ask("refresh")["devices"]:
            if row["id"] not in ids:
                continue
            dev = ids[row.pop("id")]
            row["device"] = dev
            row["retained_diagnostics"] = Counter(row.pop("diagnostics"))
            row["warnings"] = sorted(warnings[dev])
            row["paths"] = [p for p in row["paths"] if p["flow"] is not None or p["late"]
                            or p["latency_us"] or peaks[dev].get((p["index"], p["flow"]), (0,0))[1]]
            for path in row["paths"]:
                values = peaks[dev].get((path["index"], path["flow"]))
                if values:
                    path["range_us"] = values[:3]
            print(json.dumps(row))
        for n, sess in enumerate(sessions.values(), 1):
            print(json.dumps(dict(sap=n, **{k:sess[k] for k in
                  ("encoding", "channel_count", "sample_rate", "packet_time_microseconds")})))
        report(ask, devices, sessions, state.stale, clocks, elapsed)


if __name__ == "__main__":
    run(str(Path(__file__).resolve().with_name("monitor")))
