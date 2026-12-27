"""Bounded read-only snapshot. Output never contains peer names or addresses."""
import asyncio
from collections import Counter, defaultdict
from contextlib import ExitStack
import json
from pathlib import Path
import select
import socket
import struct
import subprocess
import time

from netaudio.core import _protocols as proto
from discover import allowed, discover, idx, iface, local
from inventory import inventory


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


def report(ask, devices, sessions):
    names = defaultdict(list)
    for n, (name, item) in enumerate(devices.values(), 1):
        for tx in item["tx"]:
            if name and tx.get("name"):
                names[name, tx["name"]].append((n, tx["number"]))
    for n, (_, item) in enumerate(devices.values(), 1):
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
                              endpoint_ok=endpoint_ok, manual_slots_ok=slots_ok,
                              sap=list(sessions).index(key)+1 if confirmed else None,
                              basis=match["basis"], rate=row["sample_rate"]))
        print(json.dumps(dict(device=n, tx=len(item["tx"]), rx=len(item["rx"]),
                              statuses=statuses, subscriptions=assigned, flows=table,
                              errors=item["errors"], subscription_issues=faults)))


def run(binary, duration=45, fds=()):
    with ExitStack() as stack:
        worker = stack.enter_context(subprocess.Popen(
            [binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, pass_fds=fds))

        def ask(kind, **args):
            print(json.dumps(dict(kind=kind, **args)), file=worker.stdin, flush=True)
            return json.loads(worker.stdout.readline())

        if not ask("refresh").get("ok"):
            raise RuntimeError("worker")
        devices = {}
        rows = asyncio.run(asyncio.wait_for(discover(), 14))
        for name, host, port, ver in rows:
            if host not in devices and allowed(host):
                devices[host] = (name, inventory(local, host, port, ver))
        sessions, ids = {}, {}
        counts = Counter()
        warnings = defaultdict(set)
        peaks = defaultdict(dict)
        sockets = {listen(stack, proto.SAP_MULTICAST_ADDRESS, 9875): "sap",
                   listen(stack, proto.MULTICAST_GROUP_HEARTBEAT, 8708): "heartbeat"}
        baseline = counters()
        start = time.monotonic()
        while time.monotonic() - start < duration:
            for sock in select.select(list(sockets), [], [], 0.25)[0]:
                data, anc, flags, (host, _) = sock.recvmsg(65535, 128)
                if flags or not any(l == socket.IPPROTO_IP and t == 8 and
                                    struct.unpack_from("=i", v)[0] == idx for l, t, v in anc):
                    counts["rejected"] += 1
                    continue
                kind = sockets[sock]
                if kind == "heartbeat" and host not in devices:
                    counts["unresolved_peer"] += 1
                    continue
                top = devices[host][1]["topology"] if kind == "heartbeat" else None
                result = ask(kind, hex=data.hex(), source=host, topology=top)
                if not result["ok"]:
                    reason = sap_rejection(data, result["error"]) if kind == "sap" else "parse"
                    counts[kind + "_ignored_" + reason] += 1
                    continue
                counts[kind] += 1
                if kind == "sap":
                    key = str(result["source_ipv4"]) + "/" + result["session_id"]
                    if result["delete"] and sessions.get(key, {}).get("message_hash") != result["message_hash"]:
                        counts["unmatched_delete"] += 1
                    elif result["delete"] or not result["routable"]:
                        sessions.pop(key, None)
                    else:
                        sessions[key] = result
                    continue
                dev = list(devices).index(host) + 1
                ids[result["id"]] = dev
                for field in ("rx_errors", "tx_errors"):
                    if result["traffic_fresh"] and result[field]:
                        warnings[dev].add(field)
                for path in result["paths"]:
                    if path["late_fresh"] and (path["late_increase"] or 0) > 0:
                        warnings[dev].add("late_increase")
                    if path["latency_fresh"] and path["latency_us"] is not None:
                        peaks[dev][path["index"], path["latency_sequence"]] = path["latency_us"]
                        if path["budget_ns"] and path["latency_us"] * 1000 > path["budget_ns"]:
                            warnings[dev].add("over_budget")
        diff = {k: v - baseline[k] for k, v in counters().items()}
        print(json.dumps(dict(seconds=round(time.monotonic()-start, 2), counts=counts,
                              interface_delta=diff, skipped=len(rows)-len(devices),
                              missing_heartbeat=sorted(set(range(1,len(devices)+1))-set(ids.values())))))
        for row in ask("refresh")["devices"]:
            dev = ids[row.pop("id")]
            row["device"] = dev
            row["retained_diagnostics"] = Counter(row.pop("diagnostics"))
            row["warnings"] = sorted(warnings[dev])
            row["paths"] = [p for p in row["paths"] if p["flow"] is not None or p["late"]
                            or p["latency_us"] or any(v for (i, _), v in peaks[dev].items()
                                                       if i == p["index"])]
            for path in row["paths"]:
                values = [v for (i, _), v in peaks[dev].items() if i == path["index"]]
                if values:
                    path["range_us"] = [min(values), max(values), len(values)]
            print(json.dumps(row))
        for n, sess in enumerate(sessions.values(), 1):
            print(json.dumps(dict(sap=n, **{k:sess[k] for k in
                  ("encoding", "channel_count", "sample_rate", "packet_time_microseconds")})))
        report(ask, devices, sessions)


if __name__ == "__main__":
    run(str(Path(__file__).resolve().with_name("monitor")))
