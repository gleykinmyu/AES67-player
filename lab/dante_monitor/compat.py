"""Read clock status using Core first, including the observed Ultimo variant."""
import struct


def _ultimo_layout(binding, data):
    if len(data) != 24 + 128:
        return False
    record = memoryview(data)[24:]
    if record[:4] != b"\x07\x25\x00\x20":
        return False
    if struct.unpack_from("!HH", record, 44) != (1, 52):
        return False
    vector, metadata, count, _, first, stride = struct.unpack_from("!6H", record, 84)
    if (vector, count, first, stride) != (88, 2, 96, 0x1000) or not metadata:
        return False
    return binding.parse_response("conmon_opcode", data)["opcode"] == 0x20


def parse_clock(binding, data):
    """Return (decoded status, normalized). Never change the received datagram."""
    try:
        return binding.parse_response("ptp_clock_status", data), False
    except binding.NetaudioCoreError as error:
        if error.status != 10 or not _ultimo_layout(binding, data):
            raise
    # Core 0.6.6 accepts 0x1000 as a 16-byte stride only from revision 0x0726.
    # This exact 0x0725 layout also ends with two 16-byte records at offset 96.
    copy = bytearray(data)
    struct.pack_into("!H", copy, 24 + 94, 16)
    return binding.parse_response("ptp_clock_status", bytes(copy)), True
