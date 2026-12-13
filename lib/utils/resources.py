"""Lightweight process resource monitor (RSS + CPU).

Added 2026-12-12 after the PC slowed down during a long OBS-mode run
and the bot closed, with a suspected memory leak. Logs one line a
minute (plus a baseline on the first tick) so steady growth is
visible in the bot log:

    Resources: RSS 123 MB (+45 MB since start), CPU 12%

A WARNING variant is logged when RSS grows more than
GROWTH_WARN_BYTES over the baseline or doubles it.

No new dependency (psutil is not in requirements.txt): Windows reads
go through ctypes (psapi.GetProcessMemoryInfo for the working set,
kernel32.GetProcessTimes for CPU time), with a stdlib fallback on
other platforms and graceful "unavailable" handling everywhere.
Overhead is one time check per tick and two syscalls per minute.
"""

import os
import time

from lib.utils.console import Console

LOG_INTERVAL_SECONDS = 60.0
GROWTH_WARN_BYTES = 200 * 1024 * 1024

_baseline_rss: int | None = None
_last_log_at: float | None = None
_last_cpu_seconds: float | None = None
_last_cpu_wall: float | None = None


def _rss_bytes_windows():
    import ctypes
    from ctypes import wintypes

    class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(
        handle, ctypes.byref(counters), counters.cb
    )
    if not ok:
        return None
    return int(counters.WorkingSetSize)


def _cpu_seconds_windows():
    import ctypes
    from ctypes import wintypes

    creation = wintypes.FILETIME()
    exit_time = wintypes.FILETIME()
    kernel = wintypes.FILETIME()
    user = wintypes.FILETIME()
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    ok = ctypes.windll.kernel32.GetProcessTimes(
        handle,
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel),
        ctypes.byref(user),
    )
    if not ok:
        return None

    def _to_seconds(ft):
        # FILETIME is 100ns units.
        return ((ft.dwHighDateTime << 32) | ft.dwLowDateTime) / 1e7

    return _to_seconds(kernel) + _to_seconds(user)


def rss_bytes():
    """Resident set size in bytes, or None when unavailable."""
    try:
        if os.name == "nt":
            return _rss_bytes_windows()
        import resource

        # ru_maxrss is KiB on Linux, bytes on macOS; peak, not
        # current, but close enough for a growth trend off Windows.
        return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024
    except Exception:  # noqa: BLE001 - monitor must never break the bot
        return None


def cpu_seconds():
    """Total process CPU time (kernel+user) in seconds, or None."""
    try:
        if os.name == "nt":
            return _cpu_seconds_windows()
        return time.process_time()
    except Exception:  # noqa: BLE001 - monitor must never break the bot
        return None


def _format_line(rss, baseline, cpu_percent):
    delta_mb = (rss - baseline) / (1024 * 1024)
    sign = "+" if delta_mb >= 0 else ""
    cpu = f"{cpu_percent:.0f}%" if cpu_percent is not None else "n/a"
    line = (
        f"Resources: RSS {rss / (1024 * 1024):.0f} MB "
        f"({sign}{delta_mb:.0f} MB since start), CPU {cpu}"
    )
    if rss - baseline > GROWTH_WARN_BYTES or (
        baseline > 0 and rss > 2 * baseline
    ):
        line += (
            " WARNING: memory grew a lot since start "
            "(possible leak) — consider restarting the bot"
        )
    return line


def maybe_log(now=None, rss=None, cpu=None, force=False):
    """Log resources at startup (first call) and then once per
    LOG_INTERVAL_SECONDS. Arguments are injectable for tests.
    Returns the logged line, or None when nothing was logged."""
    global _baseline_rss, _last_log_at
    global _last_cpu_seconds, _last_cpu_wall
    if now is None:
        now = time.monotonic()
    if (
        not force
        and _last_log_at is not None
        and now - _last_log_at < LOG_INTERVAL_SECONDS
    ):
        return None
    if rss is None:
        rss = rss_bytes()
    if cpu is None:
        cpu = cpu_seconds()
    if rss is None:
        # Still record the attempt time so a broken counter does
        # not retry (and log) every tick.
        _last_log_at = now
        return None
    if _baseline_rss is None:
        _baseline_rss = rss
    cpu_percent = None
    if cpu is not None and _last_cpu_seconds is not None:
        wall = now - _last_cpu_wall
        if wall > 0:
            cpu_percent = max(
                0.0, (cpu - _last_cpu_seconds) / wall * 100.0
            )
    if cpu is not None:
        _last_cpu_seconds = cpu
        _last_cpu_wall = now
    _last_log_at = now
    line = _format_line(rss, _baseline_rss, cpu_percent)
    Console.log(line)
    return line
