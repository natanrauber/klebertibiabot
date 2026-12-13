"""Lightweight process resource monitor (RSS + CPU).

Added 2026-12-12 after the PC slowed down during a long OBS-mode run
and the bot closed, with a suspected memory leak. Logs one line every
30s from a GUI timer (plus a baseline seconds after startup) so steady growth is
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
import threading
import time

from lib.utils.console import Console

LOG_INTERVAL_SECONDS = 30.0
GROWTH_WARN_BYTES = 200 * 1024 * 1024

# --- Auto-pause on resource spike (tune here) ---
# RSS spike: current reading exceeds the average of the previous
# SPIKE_HISTORY_READINGS readings by SPIKE_RSS_RATIO, with at
# least SPIKE_MIN_DELTA_BYTES absolute growth (noise guard at
# small sizes). CPU alone pauses only when sustained at/above
# SPIKE_CPU_PERCENT for SPIKE_CPU_READINGS consecutive readings
# (a single 30s CPU burst is normal during template matching).
# After auto-pausing, the detector disarms until readings
# normalize (RSS back within SPIKE_REARM_RATIO of the average)
# or SPIKE_COOLDOWN_SECONDS pass, so resuming manually is never
# fought by an immediate re-pause.
SPIKE_HISTORY_READINGS = 5
SPIKE_RSS_RATIO = 1.50
SPIKE_MIN_DELTA_BYTES = 100 * 1024 * 1024
SPIKE_CPU_PERCENT = 90.0
SPIKE_CPU_READINGS = 3
SPIKE_REARM_RATIO = 1.20
SPIKE_COOLDOWN_SECONDS = 600.0

_baseline_rss: int | None = None
_last_log_at: float | None = None
_last_cpu_seconds: float | None = None
_last_cpu_wall: float | None = None
_last_error: str | None = None
_error_logged = False
_ticks = 0
_rss_history: list[int] = []
_cpu_high_streak = 0
_spike_armed = True
_spike_paused_at: float | None = None
_auto_pause_callback = None


def set_auto_pause_callback(callback) -> None:
    """GUI registers its pause() here; called once per spike
    episode, on the GUI timer thread, so Resume works normally."""
    global _auto_pause_callback
    _auto_pause_callback = callback


def _check_spike(now, rss, cpu_percent):
    """Returns a SPIKE log line when auto-pause should fire."""
    global _cpu_high_streak, _spike_armed, _spike_paused_at
    history = _rss_history[-SPIKE_HISTORY_READINGS:]
    avg = sum(history) / len(history) if history else None
    # Re-arm once readings normalize or cooldown expires.
    if not _spike_armed:
        normalized = avg is not None and rss <= avg * SPIKE_REARM_RATIO
        cooled = (
            _spike_paused_at is not None
            and now - _spike_paused_at >= SPIKE_COOLDOWN_SECONDS
        )
        if normalized or cooled:
            _spike_armed = True
    if cpu_percent is not None and cpu_percent >= SPIKE_CPU_PERCENT:
        _cpu_high_streak += 1
    else:
        _cpu_high_streak = 0
    line = None
    if _spike_armed and avg is not None and len(history) >= 3:
        if (
            rss >= avg * SPIKE_RSS_RATIO
            and rss - avg >= SPIKE_MIN_DELTA_BYTES
        ):
            pct = (rss / avg - 1) * 100
            line = (
                f"Resources: SPIKE RSS {rss / 1048576:.0f} MB vs "
                f"avg {avg / 1048576:.0f} MB (+{pct:.0f}%) "
                "— auto-paused"
            )
    if line is None and _spike_armed and (
        _cpu_high_streak >= SPIKE_CPU_READINGS
    ):
        line = (
            f"Resources: SPIKE CPU {cpu_percent:.0f}% sustained "
            f"{_cpu_high_streak} readings — auto-paused"
        )
    _rss_history.append(rss)
    del _rss_history[:-20]
    if line is not None:
        _spike_armed = False
        _spike_paused_at = now
        Console.log(line)
        if _auto_pause_callback is not None:
            try:
                _auto_pause_callback()
            except Exception:  # noqa: BLE001 - never break monitor
                pass
    return line
_last_tick_count = 0
_last_tick_wall: float | None = None


def note_tick() -> None:
    """Count one main-loop tick (cheap; called every tick). The
    periodic log turns this into ticks/sec, which distinguishes
    CPU saturation (high CPU, low tick rate) from a starved loop."""
    global _ticks
    _ticks += 1


def last_error() -> str | None:
    return _last_error


def _rss_bytes_windows():
    """Working set via K32GetProcessMemoryInfo (kernel32) with a
    psapi fallback. The previous version called psapi with no
    argtypes and swallowed every failure, so on Natan's machine it
    returned None forever and the monitor never logged a single
    line. Now failures record the Win32 error in _last_error and
    maybe_log() reports it once instead of staying silent."""
    global _last_error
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

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    handle = kernel32.GetCurrentProcess()
    counters = PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    errors = []
    for dll_name, func_name in (
        ("kernel32", "K32GetProcessMemoryInfo"),
        ("psapi", "GetProcessMemoryInfo"),
    ):
        try:
            dll = ctypes.WinDLL(dll_name, use_last_error=True)
            func = getattr(dll, func_name)
        except Exception as e:  # noqa: BLE001 - try next provider
            errors.append(f"{func_name} unavailable: {e!r}")
            continue
        func.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
            wintypes.DWORD,
        ]
        func.restype = wintypes.BOOL
        ctypes.set_last_error(0)
        if func(handle, ctypes.byref(counters), counters.cb):
            _last_error = None
            return int(counters.WorkingSetSize)
        errors.append(
            f"{func_name} failed, Win32 error "
            f"{ctypes.get_last_error()}"
        )
    _last_error = "; ".join(errors)
    return None


def _handle_count_windows():
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    count = wintypes.DWORD(0)
    if kernel32.GetProcessHandleCount(
        kernel32.GetCurrentProcess(), ctypes.byref(count)
    ):
        return int(count.value)
    return None


def handle_count():
    """Open OS handles (Windows) or None. A steadily climbing
    handle count points at unclosed captures/windows/files."""
    try:
        if os.name == "nt":
            return _handle_count_windows()
    except Exception:  # noqa: BLE001 - monitor must never break bot
        pass
    return None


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
    except Exception as e:  # noqa: BLE001 - never break the bot
        globals()["_last_error"] = f"rss read raised {e!r}"
        return None


def cpu_seconds():
    """Total process CPU time (kernel+user) in seconds, or None."""
    try:
        if os.name == "nt":
            return _cpu_seconds_windows()
        return time.process_time()
    except Exception:  # noqa: BLE001 - monitor must never break the bot
        return None


def _format_line(
    rss, baseline, cpu_percent, threads=None, handles=None,
    tick_rate=None,
):
    delta_mb = (rss - baseline) / (1024 * 1024)
    sign = "+" if delta_mb >= 0 else ""
    cpu = f"{cpu_percent:.0f}%" if cpu_percent is not None else "n/a"
    line = (
        f"Resources: RSS {rss / (1024 * 1024):.0f} MB "
        f"({sign}{delta_mb:.0f} MB since start), CPU {cpu}"
    )
    if threads is not None:
        line += f", threads {threads}"
    if handles is not None:
        line += f", handles {handles}"
    if tick_rate is not None:
        line += f", loop {tick_rate:.1f} ticks/s"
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
    global _baseline_rss, _last_log_at, _error_logged
    global _last_cpu_seconds, _last_cpu_wall
    global _last_tick_count, _last_tick_wall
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
        # Record attempt time (retry next interval) but NEVER stay
        # silent: the first failure logs its reason once. Silence
        # here is exactly why the 2026-12-12 run had no lines.
        _last_log_at = now
        if not _error_logged:
            _error_logged = True
            Console.log(
                "Resources: unavailable "
                f"({_last_error or 'unknown error'}); "
                "will keep retrying"
            )
        return None
    if _error_logged:
        _error_logged = False
        Console.log("Resources: counters recovered")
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
    tick_rate = None
    if _last_tick_wall is not None and now > _last_tick_wall:
        tick_rate = (_ticks - _last_tick_count) / (now - _last_tick_wall)
    _last_tick_count = _ticks
    _last_tick_wall = now
    _last_log_at = now
    line = _format_line(
        rss, _baseline_rss, cpu_percent,
        threads=threading.active_count(),
        handles=handle_count(),
        tick_rate=tick_rate,
    )
    Console.log(line)
    _check_spike(now, rss, cpu_percent)
    return line
