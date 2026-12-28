import unittest
from unittest.mock import Mock

from metadata import decode, request


class MetadataTests(unittest.TestCase):
    def test_device_ids_and_fixed_query(self):
        for kind, opcode, target, tail in [
            ("make_model", "00c1", "02:00:00:00:00:01", "0000"),
            ("dante_model", "0061", "0200000000010102", "0102"),
        ]:
            with self.subTest(kind=kind):
                wire = (bytes.fromhex("ffff00200fdb0000020000000001" + tail)
                        + b"Audinate" + bytes.fromhex("0731" + opcode + "00000000"))
                binding = Mock()
                binding.build_command.return_value = wire
                self.assertEqual(request(binding, kind, target, 74), wire)
                binding.build_command.assert_called_once_with(
                    {"command": kind, "mac": target.replace(":", "")})
                for index in (0, 8, 25, 27, 31):
                    altered = bytearray(wire)
                    altered[index] ^= 1
                    binding.build_command.return_value = altered
                    with self.assertRaises(ValueError):
                        request(binding, kind, target)

    def test_invalid_request(self):
        binding = Mock()
        for target in (None, "", "000000000000", "FFFFFFFFFFFF", "not-a-device"):
            with self.assertRaises(ValueError):
                request(binding, "make_model", target)
        with self.assertRaises(ValueError):
            request(binding, "unknown", "020000000001")
        binding.build_command.assert_not_called()

    def test_reply_fields(self):
        binding = Mock()
        binding.parse_response.return_value = {
            "manufacturer": " Стенд ", "product_name": "Тест",
            "platform_model_name": "Platform", "serial_number_identifier": "private",
            "raw_record_hexadecimal": "private",
        }
        self.assertEqual(decode(binding, bytes(27) + b"\xc0"),
                         {"manufacturer": "Стенд", "model": "Тест"})
        self.assertEqual(decode(binding, bytes(27) + b"\x60"), {"platform": "Platform"})

    def test_missing_or_invalid_reply(self):
        binding = Mock()
        self.assertEqual(decode(binding, b""), {})
        self.assertEqual(decode(binding, bytes(27) + b"\x20"), {})
        binding.parse_response.assert_not_called()
        binding.parse_response.side_effect = [None, {"product_name": " "}, ValueError()]
        for _ in range(3):
            self.assertEqual(decode(binding, bytes(27) + b"\xc0"), {})
