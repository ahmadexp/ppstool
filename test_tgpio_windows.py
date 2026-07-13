import ctypes
import unittest

from tgpio_windows import (BlockStatus, Capture, CrossTimestamp, DriverInfo,
                           SetInput, StartOutput, ctl_code, format_utc,
                           parse_period_ns, validate_block)


class BackendTests(unittest.TestCase):
    def test_ioctl_numbers_match_windows_ctl_code(self):
        self.assertEqual(ctl_code(0), 0x222000)
        self.assertEqual(ctl_code(7), 0x22201C)

    def test_wire_structure_sizes(self):
        self.assertEqual(ctypes.sizeof(DriverInfo), 48)
        self.assertEqual(ctypes.sizeof(CrossTimestamp), 32)
        self.assertEqual(ctypes.sizeof(SetInput), 16)
        self.assertEqual(ctypes.sizeof(Capture), 32)
        self.assertEqual(ctypes.sizeof(StartOutput), 32)
        self.assertEqual(ctypes.sizeof(BlockStatus), 40)

    def test_period_units(self):
        self.assertEqual(parse_period_ns("1s"), 1_000_000_000)
        self.assertEqual(parse_period_ns("500 ms"), 500_000_000)
        self.assertEqual(parse_period_ns("100us"), 100_000)
        self.assertEqual(parse_period_ns("1000000"), 1_000_000)

    def test_period_rejects_invalid_values(self):
        for value in ("", "0", "-1ms", "1.5s", "later"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_period_ns(value)

    def test_block_validation(self):
        for block in (0, 1):
            validate_block(block)
        for block in (-1, 2):
            with self.subTest(block=block), self.assertRaises(ValueError):
                validate_block(block)

    def test_filetime_formatting(self):
        self.assertEqual(format_utc(0), "1601-01-01 00:00:00.0000000 UTC")
        self.assertEqual(format_utc(10_000_001),
                         "1601-01-01 00:00:01.0000001 UTC")


if __name__ == "__main__":
    unittest.main()
