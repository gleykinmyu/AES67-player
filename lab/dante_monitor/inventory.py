"""One read-only ARC snapshot for a directly routed, discovered peer."""

import json
from ipaddress import IPv4Address

from netaudio.core import binding as b


_MODERN = {"2.8.9": 0x2809, "2.8.12": 0x280C, "2.8.15": 0x280F}
_MAX_PAGES = 16


def _channels(client, fn, expected):
    if expected == 0:
        return []
    status, data = b._call_buffer(fn, client._handle, capacity=1048576)
    if status != 0:
        raise ValueError("ARC channel response")
    channels = json.loads(data)
    numbers = [channel["number"] for channel in channels]
    if numbers != list(range(1, expected + 1)):
        raise ValueError("incomplete channel list")
    return channels


def _flow(row):
    # Retain typed fields needed for attribution, never raw packet descriptors.
    result = {k: row.get(k) for k in (
        "flow_number", "flow_type", "sample_rate", "latency_nanoseconds",
        "media_type_code", "media_local_flow_id", "subscription_status_code",
        "status_code", "status_flags", "interface_state_bitmap",
        "endpoint_decoding_complete", "receiver_channel_numbers_by_flow_channel",
    )}
    identity = row.get("external_identity")
    result["external_identity"] = (
        {k: identity.get(k) for k in ("source_ipv4", "session_id")} if identity else None
    )
    endpoints = [e for e in row.get("interface_endpoints", []) if e]
    result["interface_endpoints"] = [
        {"ipv4_address": e.get("ipv4_address"), "udp_port": e.get("udp_port")}
        for e in endpoints
    ]
    if not endpoints and row.get("destination_internet_protocol_version_four_address"):
        result["interface_endpoints"].append({
            "ipv4_address": row["destination_internet_protocol_version_four_address"],
            "udp_port": row.get("destination_user_datagram_port"),
        })
    return result


def _flows(client, port, protocol):
    start = 1
    shape = None
    flows = []
    for index in range(_MAX_PAGES):
        spec = dict(command="query_receiver_flows", starting_flow=start, message_id=0x7000 + index)
        kind = "receiver_flow_page"
        if protocol:
            spec.update(command="query_modern_arc_receiver_flow_status", protocol_id=protocol)
            kind = "modern_arc_receiver_flow_status_page"
        page = b.parse_response(kind, client.request(b.build_command(spec), port))
        current = (page["protocol_id"], page["maximum_flow_slots"])
        if shape is not None and current != shape:
            raise ValueError("inventory changed")
        shape = current
        rows = page["flows"]
        numbers = {row["flow_number"] for row in rows}
        if len(numbers) != len(rows) or any(n < start for n in numbers):
            raise ValueError("invalid pagination")
        flows.extend(_flow(row) for row in rows)
        if page["page_disposition"] == "complete":
            return flows
        if page["page_disposition"] != "more_pages" or not numbers or max(numbers) >= 65535:
            raise ValueError("invalid page continuation")
        start = max(numbers) + 1
    raise ValueError("page limit")


def inventory(ip, host, port, ver):
    """The caller verifies eth0.10 and the direct route before each invocation."""
    protocol = _MODERN.get(ver)
    topology = dict(inventory_family="segmented" if protocol else "legacy",
                    complete=False, capacity=None, flows=[])
    errors = []
    result = dict(tx=[], rx=[], topology=topology, flows=[], errors=errors)
    local, peer = IPv4Address(ip), IPv4Address(host)
    if (port not in (4440, 4455) or peer == local
            or any(a.is_multicast or a.is_unspecified or a.is_loopback or a.is_reserved
                   for a in (local, peer))):
        errors.append("arc_endpoint")
        return result
    try:
        with b.CoreClient(host, port, timeout_ms=1100, attempts=1, local_ip=ip) as client:
            count = b.parse_response("channel_count", client.request(
                b.build_command({"command": "channel_count", "message_id": 0x6FFF}), port))
            capacity = count["receiver_telemetry_capacity"]
            topology["capacity"] = {key: capacity.get(key) for key in (
                "base_receive_flow_capacity", "network_interface_count", "resource_extension_offset"
            )}
            for key, fn in (("tx", client._lib.netaudio_client_get_tx_channels_json),
                            ("rx", client._lib.netaudio_client_get_rx_channels_json)):
                try:
                    result[key] = _channels(client, fn, count[key + "_count"])
                except Exception:
                    errors.append("arc_" + key)
            if count["rx_count"]:
                try:
                    flows = _flows(client, port, protocol)
                    result["flows"] = topology["flows"] = flows
                    topology["complete"] = True
                except Exception:
                    errors.append("arc_flows")
            else:
                topology["complete"] = True
            try:
                packet = b.build_command(dict(command="device_info", message_id=0x700F))
                info = b.parse_response("device_info", client.request(packet, port))
                result["arc_model"] = info.get("model_name") or info.get("model_code")
            except Exception:
                result["arc_model"] = None
    except Exception:
        # Core errors may contain device names or IP addresses.
        errors.append("arc_count_or_client")
    return result
