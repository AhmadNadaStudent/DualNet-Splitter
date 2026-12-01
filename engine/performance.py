"""System CPU, physical RAM, and dedicated GPU memory counters on Windows."""

import ctypes
import os
from ctypes import wintypes
from dataclasses import dataclass


PDH_MORE_DATA = 0x800007D2
PDH_FMT_LARGE = 0x00000400
PDH_FMT_NOSCALE = 0x00001000
PDH_FMT_NOCAP100 = 0x00008000
PDH_VALID_DATA = (0, 1)


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.DWORD),
        ("load", wintypes.DWORD),
        ("total_physical", ctypes.c_uint64),
        ("available_physical", ctypes.c_uint64),
        ("total_page_file", ctypes.c_uint64),
        ("available_page_file", ctypes.c_uint64),
        ("total_virtual", ctypes.c_uint64),
        ("available_virtual", ctypes.c_uint64),
        ("available_extended_virtual", ctypes.c_uint64),
    ]


class _CounterValue(ctypes.Structure):
    # Only the LARGE member of PDH_FMT_COUNTERVALUE's union is used.
    _fields_ = [("status", wintypes.DWORD), ("large_value", ctypes.c_int64)]


class _CounterItem(ctypes.Structure):
    _fields_ = [("name", wintypes.LPWSTR), ("value", _CounterValue)]


@dataclass(frozen=True)
class PerformanceSnapshot:
    cpu_percent: int | None = None
    ram_bytes: tuple[int, int] | None = None
    gpu_dedicated_bytes: int | None = None


class PerformanceSampler:
    """Own a PDH query on the sampling thread and publish independent metrics."""

    def __init__(self):
        self.query = wintypes.HANDLE()
        self.cpu_counter = None
        self.gpu_counter = None
        self.has_baseline = False
        self.read_memory = None
        if os.name != "nt":
            return

        self.read_memory = ctypes.WinDLL("kernel32.dll").GlobalMemoryStatusEx
        self.read_memory.argtypes = [ctypes.POINTER(_MemoryStatus)]
        self.read_memory.restype = wintypes.BOOL

        try:
            self.pdh = ctypes.WinDLL("pdh.dll")
        except OSError:
            return
        self.pdh.PdhOpenQueryW.argtypes = [
            wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE),
        ]
        self.pdh.PdhAddEnglishCounterW.argtypes = [
            wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE),
        ]
        self.pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
        self.pdh.PdhGetFormattedCounterArrayW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
            ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
        ]
        self.pdh.PdhGetFormattedCounterArrayW.restype = wintypes.DWORD
        self.pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]

        if self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) == 0:
            self.cpu_counter = self._add_counter(r"\Processor Information(_Total)\% Processor Time")
            self.gpu_counter = self._add_counter(r"\GPU Adapter Memory(*)\Dedicated Usage")

    def _add_counter(self, path):
        handle = wintypes.HANDLE()
        if self.pdh.PdhAddEnglishCounterW(self.query, path, 0, ctypes.byref(handle)) == 0:
            return handle
        return None

    def _read_counter_total(self, counter):
        if counter is None:
            return None

        size, count = wintypes.DWORD(), wintypes.DWORD()
        read = self.pdh.PdhGetFormattedCounterArrayW
        flags = PDH_FMT_LARGE | PDH_FMT_NOSCALE | PDH_FMT_NOCAP100
        if read(counter, flags, ctypes.byref(size), ctypes.byref(count), None) != PDH_MORE_DATA:
            return None
        buffer = ctypes.create_string_buffer(size.value)
        if read(counter, flags, ctypes.byref(size), ctypes.byref(count), buffer) != 0:
            return None
        items = (_CounterItem * count.value).from_buffer(buffer)
        values = [item.value.large_value for item in items if item.value.status in PDH_VALID_DATA]
        return sum(values) if values else None

    def _read_ram(self):
        status = _MemoryStatus(length=ctypes.sizeof(_MemoryStatus))
        if self.read_memory is None or not self.read_memory(ctypes.byref(status)):
            return None
        return status.total_physical - status.available_physical, status.total_physical

    def sample(self):
        ram = self._read_ram()
        if not self.query or self.pdh.PdhCollectQueryData(self.query) != 0:
            self.has_baseline = False
            return PerformanceSnapshot(ram_bytes=ram)

        cpu = self._read_counter_total(self.cpu_counter) if self.has_baseline else None
        self.has_baseline = True
        if cpu is not None:
            cpu = max(0, min(100, cpu))
        return PerformanceSnapshot(cpu, ram, self._read_counter_total(self.gpu_counter))

    def close(self):
        if self.query:
            self.pdh.PdhCloseQuery(self.query)
            self.query = wintypes.HANDLE()
