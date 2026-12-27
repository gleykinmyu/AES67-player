import struct
import unittest

from compat import parse_clock


def fixture():
    data = bytearray(152)
    struct.pack_into("!HH", data, 0, 0xffff, len(data))
    data[16:24] = b"Audinate"
    struct.pack_into("!HH", data, 24, 0x0725, 0x0020)
    struct.pack_into("!HH", data, 24 + 44, 1, 52)
    struct.pack_into("!6H", data, 24 + 84, 88, 8, 2, 0, 96, 0x1000)
    return data


class FakeCore:
    class NetaudioCoreError(RuntimeError):
        status = 10

    def __init__(self, reject=True):
        self.calls = []
        self.reject = reject

    def parse_response(self, kind, data):
        if kind == "conmon_opcode":
            return {"opcode": 32 if data[16:24] == b"Audinate" else 0}
        self.calls.append(bytes(data))
        if len(self.calls) == 1 and self.reject:
            raise self.NetaudioCoreError()
        return {"status_supported": True}


class CompatTests(unittest.TestCase):
    def test_native_first(self):
        core = FakeCore(False)
        data = fixture()
        self.assertFalse(parse_clock(core, data)[1])
        self.assertEqual(core.calls, [data])

    def test_only_stride_changes(self):
        core = FakeCore()
        data = fixture()
        original = bytes(data)
        self.assertEqual(parse_clock(core, data), ({"status_supported": True}, True))
        self.assertEqual(original, data)
        self.assertEqual(core.calls, [original, original[:118] + b"\x00\x10" + original[120:]])

    def test_reject_other_layouts(self):
        for offset in (-8, 0, 2, 44, 46, 84, 86, 88, 92, 94):
            with self.subTest(offset=offset):
                data = fixture()
                struct.pack_into("!H", data, 24 + offset, 0)
                core = FakeCore()
                with self.assertRaises(core.NetaudioCoreError):
                    parse_clock(core, data)
                self.assertEqual(len(core.calls), 1)
        for data in (fixture()[:-1], fixture() + b"x"):
            with self.assertRaises(FakeCore.NetaudioCoreError):
                parse_clock(FakeCore(), data)

    def test_other_errors_are_not_retried(self):
        core = FakeCore()

        class OtherError(core.NetaudioCoreError):
            status = 4

        core.NetaudioCoreError = OtherError
        with self.assertRaises(OtherError):
            parse_clock(core, fixture())
        self.assertEqual(len(core.calls), 1)
