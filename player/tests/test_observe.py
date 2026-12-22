import struct

from player.observe import Counters


def test_sender_headers():
    counters = Counters()

    def header(seq, ts, stream=1):
        data = bytearray(54)
        data[14] = 0x45
        struct.pack_into("!BBHII", data, 42, 128, 98, seq, ts, stream)
        return data

    counters.packet(b"short")
    counters.packet(header(65535, 2**32 - 48))
    counters.packet(header(0, 0))
    assert counters.total == 2 and counters.gaps == counters.timestamps == 0
    counters.packet(header(2, 96))
    counters.packet(header(1, 4800, 2))
    assert counters.total == 4
    assert counters.gaps == counters.timestamps == counters.restarts == 1
