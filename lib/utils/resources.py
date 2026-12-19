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
# Sample every 5s for spike detection (5-reading average = last
# ~25s); the log line itself still only prints every 30s.
SAMPLE_INTERVAL_SECONDS = 5.0
GROWTH_WARN_BYTES = 200 * 1024 * 1024

# --- Auto-pause on resource spike (tune here) ---
# RSS spike: current reading exceeds the average of the previous
# SPIKE_HISTORY_READINGS readings by SPIKE_RSS_RATIO, with at
# least SPIKE_MIN_DELTA_BYTES absolute growth (noise guard at
# small sizes). CPU alone pauses only when sustained at/above
# SPIKE_CPU_PERCENT for SPIKE_CPU_READINGS consecutive readings
# (6 x 5s = 30s sustained; Natan's 2026-12-13 test showed 3
# readings reacted too fast -- normal attack/walk bursts run
# 90-134% of one core, and he wants a few more seconds to
# validate before the trigger fires).
# After auto-pausing, the detector disarms until readings
# normalize (RSS back within SPIKE_REARM_RATIO of the average)
# or SPIKE_COOLDOWN_SECONDS pass, so resuming manually is never
# fought by an immediate re-pause. While paused (auto or manual)
# the detector never fires or logs SPIKE at all, and a manual
# resume starts a fresh sustained window from zero.
SPIKE_HISTORY_READINGS = 5
SPIKE_RSS_RATIO = 1.50
SPIKE_MIN_DELTA_BYTES = 100 * 1024 * 1024
SPIKE_CPU_PERCENT = 90.0
SPIKE_CPU_READINGS = 6
SPIKE_REARM_RATIO = 1.20
SPIKE_COOLDOWN_SECONDS = 600.0
# Sustained-growth rule: a slow leak on a ~100MB process never
# trips +50% vs the 25s average, so also auto-pause when RSS
# reaches BOTH baseline + BASELINE_GROWTH_PAUSE_BYTES and
# BASELINE_GROWTH_RATIO x baseline, once per episode. Both are
# required because the baseline is sampled cold (~64MB before
# OpenCV/templates/capture warm up): 2x alone is only 128MB,
# inside the normal 130-161MB working set seen 2026-12-18,
# which fell back to 93-119MB seconds later -- not a leak.
BASELINE_GROWTH_PAUSE_BYTES = 150 * 1024 * 1024
BASELINE_GROWTH_RATIO = 2.0

_baseline_rss: int | None = None
_last_log_at: float | None = None
_last_sample_at: float | None = None
_cpu_error_logged = False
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
_is_paused_provider = None
_was_paused = False


def set_auto_pause_callback(callback) -> None:
    """GUI registers its pause() here; called once per spike
    episode, on the GUI timer thread, so Resume works normally."""
    global _auto_pause_callback
    _auto_pause_callback = callback


def set_is_paused_provider(provider) -> None:
    """GUI registers Status.is_paused here so the detector can
    stay silent while paused (auto or manual) and demand a fresh
    sustained window after a manual resume."""
    global _is_paused_provider
    _is_paused_provider = provider


def _check_spike(now, rss, cpu_percent, baseline=None, paused=None):
    """Returns a SPIKE log line when auto-pause should fire."""
    global _cpu_high_streak, _spike_armed, _spike_paused_at
    global _was_paused
    if paused is None and _is_paused_provider is not None:
        try:
            paused = bool(_is_paused_provider())
        except Exception:  # noqa: BLE001 - never break monitor
            paused = False
    if paused:
        # Already paused (auto or manual): never fire or log
        # SPIKE. The 2026-12-13 log re-fired every 5s while
        # paused because the CPU streak kept counting and the
        # re-arm cooldown logic let it trigger again. Reset the
        # streak so a manual resume needs a fresh full window.
        _was_paused = True
        _cpu_high_streak = 0
        _rss_history.append(rss)
        del _rss_history[:-20]
        return None
    if _was_paused:
        # Just resumed: fresh sustained window from zero, so the
        # first high reading after Resume cannot instantly
        # re-pause.
        _was_paused = False
        _cpu_high_streak = 0
    history = _rss_history[-SPIKE_HISTORY_READINGS:]
    avg = sum(history) / len(history) if history else None
    # Re-arm once readings normalize or cooldown expires.
    if not _spike_armed:
        normalized = avg is not None and rss <= avg * SPIKE_REARM_RATIO
        if baseline:
            # A plateaued leak must not re-arm via the average
            # catching up; require real clearance below the
            # baseline-growth threshold (with hysteresis).
            normalized = normalized and (
                rss < baseline + BASELINE_GROWTH_PAUSE_BYTES * 2 / 3
                and rss < baseline * (BASELINE_GROWTH_RATIO - 0.2)
            )
        cooled = (
            _spike_paused_at is not None
            and now - _spike_paused_at >= SPIKE_COOLDOWN_SECONDS
        )
        if normalized or cooled:
            _spike_armed = True
    if (
        _spike_armed
        and cpu_percent is not None
        and cpu_percent >= SPIKE_CPU_PERCENT
    ):
        _cpu_high_streak += 1
    else:
        # Also reset while disarmed: otherwise the streak built
        # up during cooldown fires the instant it re-arms.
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
    if line is None and _spike_armed and baseline:
        if (
            rss >= baseline + BASELINE_GROWTH_PAUSE_BYTES
            and rss >= baseline * BASELINE_GROWTH_RATIO
        ):
            line = (
                f"Resources: SPIKE RSS {rss / 1048576:.0f} MB vs "
                f"baseline {baseline / 1048576:.0f} MB "
                f"(+{(rss - baseline) / 1048576:.0f} MB sustained "
                "growth) — auto-paused"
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


SLOW_TICK_SECONDS = 0.25
SLOW_TICK_LOG_INTERVAL_SECONDS = 5.0
_current_action = "idle"
_last_slow_log_at: float | None = None
_slow_suppressed = 0


def set_current_action(name: str) -> None:
    """Name the action/module the main loop is executing, so a
    slow-tick log can blame the right module."""
    global _current_action
    _current_action = name


def note_slow_tick(duration: float, now=None):
    """Log ticks slower than SLOW_TICK_SECONDS, throttled to one
    line per SLOW_TICK_LOG_INTERVAL_SECONDS with a suppressed
    count, naming the action that ran that tick."""
    global _last_slow_log_at, _slow_suppressed
    if duration < SLOW_TICK_SECONDS:
        return None
    if now is None:
        now = time.monotonic()
    if (
        _last_slow_log_at is not None
        and now - _last_slow_log_at < SLOW_TICK_LOG_INTERVAL_SECONDS
    ):
        _slow_suppressed += 1
        return None
    extra = (
        f" (+{_slow_suppressed} more slow ticks suppressed)"
        if _slow_suppressed
        else ""
    )
    _slow_suppressed = 0
    _last_slow_log_at = now
    line = (
        f"Slow tick: {_current_action} took "
        f"{duration * 1000:.0f}ms{extra}"
    )
    Console.log(line)
    return line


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


def _filetime_to_seconds(ft):
    # FILETIME is 100ns units split across two DWORDs.
    return ((ft.dwHighDateTime << 32) | ft.dwLowDateTime) / 1e7


def _cpu_seconds_windows():
    # Proper argtypes/restype are essential: without them ctypes
    # truncates the 64-bit HANDLE from GetCurrentProcess to a
    # 32-bit int, GetProcessTimes fails with an invalid handle,
    # and CPU stayed "n/a" forever on Natan's machine (the RSS
    # reader already set restype, which is why RSS worked).
    global _last_error
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    creation = wintypes.FILETIME()
    exit_time = wintypes.FILETIME()
    kernel = wintypes.FILETIME()
    user = wintypes.FILETIME()
    ctypes.set_last_error(0)
    ok = kernel32.GetProcessTimes(
        kernel32.GetCurrentProcess(),
        ctypes.byref(creation),
        ctypes.byref(exit_time),
        ctypes.byref(kernel),
        ctypes.byref(user),
    )
    if not ok:
        _last_error = (
            "GetProcessTimes failed, Win32 error "
            f"{ctypes.get_last_error()}"
        )
        return None

    return _filetime_to_seconds(kernel) + _filetime_to_seconds(user)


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
    except Exception as e:  # noqa: BLE001 - never break the bot
        globals()["_last_error"] = f"cpu read raised {e!r}"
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
    """Sample resources every SAMPLE_INTERVAL_SECONDS (5s, for
    spike detection) and log a line every LOG_INTERVAL_SECONDS
    (30s), at startup, and immediately on spike. Called by the
    GUI timer every 5s. Arguments injectable for tests. Returns
    the logged line, or None when sampled without logging.

    CPU% is percent of ONE core (100% = one core saturated; can
    exceed 100 on multi-thread load), not divided by core count,
    so the sustained-CPU spike threshold stays meaningful."""
    global _baseline_rss, _last_log_at, _last_sample_at, _error_logged
    global _cpu_error_logged
    global _last_cpu_seconds, _last_cpu_wall
    global _last_tick_count, _last_tick_wall
    if now is None:
        now = time.monotonic()
    if (
        not force
        and _last_sample_at is not None
        and now - _last_sample_at < SAMPLE_INTERVAL_SECONDS
    ):
        return None
    _last_sample_at = now
    if rss is None:
        rss = rss_bytes()
    if cpu is None:
        cpu = cpu_seconds()
    if rss is None:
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
    if cpu is None and not _cpu_error_logged:
        _cpu_error_logged = True
        Console.log(
            "Resources: CPU unavailable "
            f"({_last_error or 'unknown error'}); "
            "will keep retrying"
        )
    if cpu is not None and _cpu_error_logged:
        _cpu_error_logged = False
        Console.log("Resources: CPU counter recovered")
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
    spike_line = _check_spike(now, rss, cpu_percent, _baseline_rss)
    due = (
        force
        or _last_log_at is None
        or now - _last_log_at >= LOG_INTERVAL_SECONDS
    )
    if not due:
        return spike_line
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
    return line
