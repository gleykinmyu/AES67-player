"""Only read ConMon product and platform labels, without exporting identifiers."""

import re
import struct


_QUERIES = {"make_model": 0x00C1, "dante_model": 0x0061}
_RESPONSES = {
    0x00C0: ("make_model", {"manufacturer": "manufacturer", "model": "product_name"}),
    0x0060: ("dante_model", {"platform": "platform_model_name"}),
}


def request(binding, kind, mac, mid=None):
    # NetAudio 0.6.6 uses a fixed sequence for both version queries.
    del mid
    if kind not in _QUERIES or not isinstance(mac, str):
        raise ValueError("Invalid identity query")
    target = mac.replace(":", "")
    if not re.fullmatch(r"[0-9a-fA-F]{12}(?:[0-9a-fA-F]{4})?", target):
        raise ValueError("Invalid device ID")
    device_id = bytes.fromhex(target).ljust(8, b"\0")
    if device_id[:6] in (bytes(6), b"\xff" * 6):
        raise ValueError("Invalid device ID")
    packet = binding.build_command({"command": kind, "mac": target})
    expected = struct.pack("!HHHH8s8sHHI", 0xffff, 32, 0x0fdb, 0, device_id,
                           b"Audinate", 0x0731, _QUERIES[kind], 0)
    if packet != expected:
        raise ValueError("Unexpected identity request")
    return bytes(packet)


def decode(binding, data):
    spec = _RESPONSES.get(int.from_bytes(data[26:28], "big"))
    if not spec:
        return {}
    kind, fields = spec
    try:
        row = binding.parse_response(kind, data)
    except Exception:
        return {}
    if not isinstance(row, dict):
        return {}
    labels = {}
    for key, field in fields.items():
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            labels[key] = value.strip()
    return labels
