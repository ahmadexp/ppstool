"""Native Windows client for the Intel TGPIO KMDF driver."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import os
import sys
from typing import Optional


DEVICE_PATH = r"\\.\TGPIO"
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
HNS_PER_SECOND = 10_000_000
NS_PER_SECOND = 1_000_000_000


def ctl_code(index: int) -> int:
    # CTL_CODE(FILE_DEVICE_UNKNOWN, 0x800 + index, METHOD_BUFFERED,
    #          FILE_ANY_ACCESS)
    return (0x22 << 16) | ((0x800 + index) << 2)


IOCTL_GET_INFO = ctl_code(0)
IOCTL_CROSSTSTAMP = ctl_code(1)
IOCTL_SET_INPUT = ctl_code(2)
IOCTL_READ_CAPTURE = ctl_code(3)
IOCTL_START_OUTPUT = ctl_code(4)
IOCTL_STOP_OUTPUT = ctl_code(5)
IOCTL_INVERT_OUTPUT = ctl_code(6)
IOCTL_GET_BLOCK = ctl_code(7)

EDGE = {"Rising": 0, "Falling": 1, "Both": 2}
MODE = {0: "Off", 1: "Input", 2: "Output"}


class DriverInfo(ctypes.Structure):
    _pack_ = 8
    _fields_ = [
        ("art_frequency_hz", ctypes.c_uint64),
        ("tsc_art_numerator", ctypes.c_uint32),
        ("tsc_art_denominator", ctypes.c_uint32),
        ("tsc_adjust", ctypes.c_uint64),
        ("block_count", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32),
        ("mmio_base", ctypes.c_uint64 * 2),
    ]


class CrossTimestamp(ctypes.Structure):
    _pack_ = 8
    _fields_ = [(name, ctypes.c_uint64) for name in
                ("tsc_before", "tsc_after", "systime_100ns", "art_cycles")]


class SetInput(ctypes.Structure):
    _pack_ = 8
    _fields_ = [(name, ctypes.c_uint32) for name in
                ("block", "enable", "edge", "reserved")]


class Capture(ctypes.Structure):
    _pack_ = 8
    _fields_ = [(name, ctypes.c_uint64) for name in
                ("event_count", "art_cycles", "tsc_now", "systime_100ns")]


class StartOutput(ctypes.Structure):
    _pack_ = 8
    _fields_ = [
        ("block", ctypes.c_uint32), ("reserved", ctypes.c_uint32),
        ("high_cycles", ctypes.c_uint64), ("low_cycles", ctypes.c_uint64),
        ("first_edge_art", ctypes.c_uint64),
    ]


class BlockStatus(ctypes.Structure):
    _pack_ = 8
    _fields_ = [
        ("mode", ctypes.c_uint32), ("ctl", ctypes.c_uint32),
        ("compv", ctypes.c_uint64), ("piv", ctypes.c_uint64),
        ("event_count", ctypes.c_uint64),
        ("flop_high", ctypes.c_uint32), ("reserved", ctypes.c_uint32),
    ]


class TgpioError(OSError):
    pass


def parse_period_ns(text: str) -> int:
    value = text.strip().lower().replace(" ", "")
    units = (("ms", 1_000_000), ("us", 1_000), ("ns", 1), ("s", NS_PER_SECOND))
    for suffix, multiplier in units:
        if value.endswith(suffix):
            number = value[:-len(suffix)]
            break
    else:
        number, multiplier = value, 1
    try:
        result = int(number) * multiplier
    except ValueError as exc:
        raise ValueError("Use a whole-number period such as 1s, 500ms, or 1000000ns") from exc
    if result <= 0 or result > 0xFFFFFFFFFFFFFFFF:
        raise ValueError("Period must be greater than zero")
    return result


def validate_block(block: int) -> None:
    if block not in (0, 1):
        raise ValueError("Hardware block must be 0 or 1")


def hns_to_datetime(value: int) -> datetime:
    if value < 0:
        raise ValueError("Windows timestamp cannot be negative")
    return FILETIME_EPOCH + timedelta(microseconds=value // 10)


def format_utc(value: int) -> str:
    instant = hns_to_datetime(value)
    fraction = value % HNS_PER_SECOND
    return instant.strftime("%Y-%m-%d %H:%M:%S") + f".{fraction:07d} UTC"


def is_admin() -> bool:
    if os.name != "nt":
        return False
    return bool(ctypes.windll.shell32.IsUserAnAdmin())


def relaunch_as_admin() -> bool:
    """Ask UAC to relaunch this program. Return true when launch succeeded."""
    if os.name != "nt":
        return False
    script = os.path.abspath(sys.argv[0])
    if getattr(sys, "frozen", False):
        executable, parameters = sys.executable, ""
    else:
        executable = sys.executable
        parameters = subprocess_list2cmdline([script, *sys.argv[1:]])
    result = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable,
                                                 parameters, os.getcwd(), 1)
    return result > 32


def subprocess_list2cmdline(args: list[str]) -> str:
    import subprocess
    return subprocess.list2cmdline(args)


@dataclass(frozen=True)
class CaptureReading:
    event_count: int
    art_cycles: int
    utc_100ns: int

    @property
    def utc_text(self) -> str:
        return format_utc(self.utc_100ns)


class TgpioDevice:
    """Persistent handle to the administrator-only TGPIO device."""

    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

    def __init__(self, path: str = DEVICE_PATH) -> None:
        if os.name != "nt":
            raise TgpioError("The TGPIO Windows backend only runs on Windows")
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._kernel32.CreateFileW.restype = wintypes.HANDLE
        self._kernel32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
                                               wintypes.DWORD, wintypes.LPVOID,
                                               wintypes.DWORD, wintypes.DWORD,
                                               wintypes.HANDLE]
        self._kernel32.DeviceIoControl.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
            wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        ]
        self._kernel32.DeviceIoControl.restype = wintypes.BOOL
        self._kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self._kernel32.CloseHandle.restype = wintypes.BOOL
        self.handle = self._kernel32.CreateFileW(path, 0xC0000000, 0, None, 3, 0, None)
        if self.handle == self.INVALID_HANDLE_VALUE:
            self.handle = None
            self._raise_last_error("Cannot open TGPIO driver")

    def close(self) -> None:
        if self.handle is not None:
            self._kernel32.CloseHandle(self.handle)
            self.handle = None

    def __enter__(self) -> "TgpioDevice":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _raise_last_error(self, context: str) -> None:
        code = ctypes.get_last_error()
        detail = ctypes.FormatError(code).strip()
        raise TgpioError(code, f"{context}: {detail}")

    def _ioctl(self, code: int, input_value: Optional[ctypes.Structure] = None,
               output_type: Optional[type[ctypes.Structure]] = None):
        output = output_type() if output_type else None
        returned = wintypes.DWORD()
        in_ptr = ctypes.byref(input_value) if input_value is not None else None
        in_size = ctypes.sizeof(input_value) if input_value is not None else 0
        out_ptr = ctypes.byref(output) if output is not None else None
        out_size = ctypes.sizeof(output) if output is not None else 0
        if not self._kernel32.DeviceIoControl(self.handle, code, in_ptr, in_size,
                                              out_ptr, out_size, ctypes.byref(returned), None):
            self._raise_last_error(f"TGPIO request 0x{code:08X} failed")
        return output

    def info(self) -> DriverInfo:
        return self._ioctl(IOCTL_GET_INFO, output_type=DriverInfo)

    def crosstimestamp(self) -> CrossTimestamp:
        return self._ioctl(IOCTL_CROSSTSTAMP, output_type=CrossTimestamp)

    def status(self, block: int) -> BlockStatus:
        validate_block(block)
        value = ctypes.c_uint32(block)
        return self._ioctl(IOCTL_GET_BLOCK, value, BlockStatus)

    def set_input(self, block: int, edge: str = "Rising", enable: bool = True) -> None:
        validate_block(block)
        if edge not in EDGE:
            raise ValueError(f"Unknown edge {edge!r}; choose Rising, Falling, or Both")
        self._ioctl(IOCTL_SET_INPUT, SetInput(block, int(enable), EDGE[edge], 0))

    def read_capture(self, block: int) -> CaptureReading:
        validate_block(block)
        raw = self._ioctl(IOCTL_READ_CAPTURE, ctypes.c_uint32(block), Capture)
        info, cross = self.info(), self.crosstimestamp()
        if not info.art_frequency_hz:
            raise TgpioError("The driver did not report an ART frequency")
        delta = int(raw.art_cycles) - int(cross.art_cycles)
        utc = int(cross.systime_100ns) + delta * HNS_PER_SECOND // int(info.art_frequency_hz)
        return CaptureReading(int(raw.event_count), int(raw.art_cycles), utc)

    def start_output(self, block: int, period_ns: int, align_utc_second: bool) -> tuple[int, int]:
        validate_block(block)
        if period_ns <= 0:
            raise ValueError("Period must be greater than zero")
        info, cross = self.info(), self.crosstimestamp()
        frequency = int(info.art_frequency_hz)
        if not frequency:
            raise TgpioError("The driver did not report an ART frequency")
        period_cycles = period_ns * frequency // NS_PER_SECOND
        if period_cycles < 2:
            raise ValueError("Period is below two ART cycles")
        first_edge = 0
        if align_utc_second:
            target = (int(cross.systime_100ns) // HNS_PER_SECOND + 1) * HNS_PER_SECOND
            if target - int(cross.systime_100ns) < HNS_PER_SECOND // 10:
                target += HNS_PER_SECOND
            first_edge = int(cross.art_cycles) + ((target - int(cross.systime_100ns)) * frequency // HNS_PER_SECOND)
        high_cycles = period_cycles // 2
        low_cycles = period_cycles - high_cycles
        self._ioctl(IOCTL_START_OUTPUT,
                    StartOutput(block, 0, high_cycles, low_cycles, first_edge))
        actual_ns = period_cycles * NS_PER_SECOND // frequency
        return period_cycles, actual_ns

    def stop_output(self, block: int) -> None:
        validate_block(block)
        self._ioctl(IOCTL_STOP_OUTPUT, ctypes.c_uint32(block))

    def invert_output(self, block: int) -> None:
        validate_block(block)
        self._ioctl(IOCTL_INVERT_OUTPUT, ctypes.c_uint32(block))
