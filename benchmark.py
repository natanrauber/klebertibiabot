"""Benchmark the image locator and the decision loop (klebertibiabot).

Two modes, both run on the real screen with the Tibia client open and
logged in, on the server and monitor the bot is configured for:

  - image locator (default): how long the bot's image-location work takes
    (screenshot, get_pos, get_all_pos, locate_window, each GameUI.locate*
    method, and a "setup cycle" of the locates the bot runs when setting up).
    See issue #16.
  - decision loop (--play): the bot actually plays for --duration seconds
    (attack/loot/walk/heal) while the state checks that drive every
    decision are timed (hasTarget, isAttacking, Healer.isWounded,
    WindowManager.isActive/activate) and the actions taken are counted.
    See issue #22.

    python benchmark.py [--iterations N] [--server Tibia.com|Pagodera]
                        [--monitor N] [--output results.json]
    python benchmark.py --play [--duration SECONDS]
                        [--server Tibia.com|Pagodera] [--monitor N]
                        [--output results.json]

Timings are meaningful even when nothing matches (the cost is the screenshot
plus the template match), but the "matches" column tells you whether the
client was actually visible. If every locate reports 0 matches, check that
the client is open, logged in, and on the selected server and monitor.
"""

import argparse
import json
import os
import statistics
import sys
import threading
import time

from lib.config import Config
from lib.utils.dir import Dir
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI


def _percentile(values, q):
    """Nearest-rank percentile of a non-empty list of numbers."""
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(q * len(ordered)))
    return ordered[index]


def _stats(durations, matches, errors):
    """Summary stats for one operation, durations in seconds."""
    ms = [d * 1000.0 for d in durations]
    return {
        "n": len(ms),
        "mean_ms": round(statistics.fmean(ms), 1),
        "median_ms": round(statistics.median(ms), 1),
        "p95_ms": round(_percentile(ms, 0.95), 1),
        "min_ms": round(min(ms), 1),
        "max_ms": round(max(ms), 1),
        "matches": matches,
        "errors": errors,
    }


def _time_operation(fn, iterations):
    """Run fn iterations times (after one warmup run) and time each call.

    Returns (durations, matches, errors). A call counts as a match when it
    returns a truthy value; an exception counts as an error and its duration
    is still recorded.
    """
    fn()  # warmup, untimed
    durations = []
    matches = 0
    errors = 0
    for _ in range(iterations):
        start = time.perf_counter()
        try:
            result = fn()
            if result:
                matches += 1
        except Exception:
            errors += 1
        durations.append(time.perf_counter() - start)
    return durations, matches, errors


def _print_table(results):
    header = (
        f"{'operation':<34}{'n':>4}{'mean':>9}{'median':>9}{'p95':>9}"
        f"{'min':>9}{'max':>9}{'match':>7}{'err':>5}"
    )
    print(header)
    print("-" * len(header))
    for name, stat in results.items():
        print(
            f"{name:<34}{stat['n']:>4}{stat['mean_ms']:>9.1f}"
            f"{stat['median_ms']:>9.1f}{stat['p95_ms']:>9.1f}"
            f"{stat['min_ms']:>9.1f}{stat['max_ms']:>9.1f}"
            f"{stat['matches']:>7}{stat['errors']:>5}"
        )
    print("times in ms; match = calls that found something")


class _PlayRecorder:
    """Thread-safe recorder for play-mode timings and action counts.

    The Healer runs in its own thread while the main thread runs the
    decision loop, so both record into the same tables.
    """

    def __init__(self):
        self._lock = threading.Lock()
        # name -> {"calls", "total_ms", "true", "errors"}
        self.checks = {}
        # name -> count
        self.actions = {}

    def timed(self, name, fn):
        """Wrap fn so each call's duration is recorded."""

        def wrapper(*args, **kwargs):
            start = time.perf_counter()
            result = None
            raised = False
            try:
                result = fn(*args, **kwargs)
            except Exception:
                raised = True
                raise
            finally:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                with self._lock:
                    entry = self.checks.setdefault(
                        name,
                        {"calls": 0, "total_ms": 0.0, "true": 0, "errors": 0},
                    )
                    entry["calls"] += 1
                    entry["total_ms"] += elapsed_ms
                    if result:
                        entry["true"] += 1
                    if raised:
                        entry["errors"] += 1
            return result

        return wrapper

    def counted(self, name, fn):
        """Wrap fn so each call is counted (actions sleep by design, so
        their duration is not a useful number)."""

        def wrapper(*args, **kwargs):
            with self._lock:
                self.actions[name] = self.actions.get(name, 0) + 1
            return fn(*args, **kwargs)

        return wrapper


def _run_play(args, environment):
    """Playable benchmark (issue #22).

    Runs the bot's real decision loop (executeAction) for --duration seconds
    with the client open and logged in, actually playing, while timing the
    state checks that drive every decision. The bot is paused again
    afterwards so its worker threads stop. Returns 0 on success.
    """
    # Imports that need Windows (win32) live here, so the image-locator
    # benchmark above still runs on other platforms.
    try:
        import lib.action as action_mod
        import lib.modules.attack as attack_mod
        import lib.modules.loot as loot_mod
        import lib.modules.walk as walk_mod
        from lib.action import executeAction
        from lib.modules.attack import setupAttack
        from lib.modules.heal import Healer
        from lib.utils.status import Status
        from lib.utils.window_manager import WindowManager
    except ImportError as e:
        print(f"play mode needs Windows (missing module: {e})")
        return 2

    recorder = _PlayRecorder()

    # Time the state checks that read the game. executeAction resolves these
    # names in lib.action (it imported them by name), so patch them there
    # as well as where they are defined.
    for module, name in (
        (attack_mod, "hasTarget"),
        (attack_mod, "isAttacking"),
    ):
        wrapped = recorder.timed(name, getattr(module, name))
        setattr(module, name, wrapped)
        setattr(action_mod, name, wrapped)

    # Healer.isWounded is an instance method; patching the class covers the
    # Healer thread that executeAction starts.
    Healer.isWounded = recorder.timed("Healer.isWounded", Healer.isWounded)

    # WindowManager ops are staticmethods reached through the class; re-wrap
    # as staticmethods so every caller (Keyboard, Mouse, executeAction) is
    # timed.
    WindowManager.isActive = staticmethod(
        recorder.timed("WindowManager.isActive", WindowManager.isActive)
    )
    WindowManager.activate = staticmethod(
        recorder.timed("WindowManager.activate", WindowManager.activate)
    )

    # Count the actions taken; their durations include sleeps by design, so
    # only the counts are recorded.
    for module, name in (
        (attack_mod, "attack"),
        (loot_mod, "loot"),
        (walk_mod, "walk"),
    ):
        wrapped = recorder.counted(f"action:{name}", getattr(module, name))
        setattr(module, name, wrapped)
        setattr(action_mod, name, wrapped)

    # The state checks need located windows (battle window + target pixel for
    # hasTarget/isAttacking, health bar for Healer.isWounded). Run the setup
    # cycle first; abort with a clear message if the client is not visible.
    print("locating windows for the play run...")
    for name, fn in (
        ("locateHealthBar", GameUI.locateHealthBar),
        ("locateGameWindow", GameUI.locateGameWindow),
        ("locateBattleWindow", GameUI.locateBattleWindow),
        ("locateStatsWindow", GameUI.locateStatsWindow),
        ("locateMap", GameUI.locateMap),
    ):
        if not fn():
            print(f"setup failed: {name} did not match — is the client open "
                  f"and logged in on {environment['server']}?")
            return 2
    # The ring slot is not required here: play mode never enables the
    # Ring module, and Tibia.com has no empty_ring_slot.png template
    # (only Pagodera does), so requiring locateRingSlot aborted every
    # Tibia.com --play run before it started. Locate it when the
    # template exists, but only warn if it does not match.
    ring_template = f"{Dir.INTERFACE}/empty_ring_slot.png"
    if os.path.exists(ring_template):
        if not GameUI.locateRingSlot():
            print("note: locateRingSlot did not match; continuing "
                  "(ring is not used in play mode)")
    else:
        print(f"note: no ring template for {environment['server']} "
              f"({ring_template}); skipping locateRingSlot")
    if not setupAttack():
        print("setup failed: setupAttack did not find the battle window — "
              f"is the client open and logged in on {environment['server']}?")
        return 2

    # Enable the modules the decision loop exercises. Only attack/loot/walk/
    # heal: no Drop/Destroy (destructive) and no stats modules (they consume
    # supplies). Walk needs no hunt here; walk() is a no-op without
    # waypoints and walkOnCooldown is still measured as a check.
    Config.setAttack(True)
    Config.setLoot(True)
    Config.setWalk(True)
    Config.setHeal(True)

    print()
    print("decision-loop benchmark (play mode)")
    print(
        f"server={environment['server']} monitor={environment['monitor']} "
        f"duration={args.duration}s"
    )
    print("the bot WILL play (attack/loot/walk/heal) for this long. "
          "Press Ctrl+C to stop early.")

    Status.resume()
    run_start = time.monotonic()
    deadline = run_start + args.duration
    tick_durations = []
    tick_errors = 0
    try:
        while time.monotonic() < deadline:
            start = time.perf_counter()
            try:
                executeAction()
            except Exception:
                tick_errors += 1
            tick_durations.append(time.perf_counter() - start)
    except KeyboardInterrupt:
        print("stopped early by Ctrl+C")
    finally:
        Status.pause()
    elapsed = time.monotonic() - run_start

    tick_stat = _stats(tick_durations, 0, tick_errors) if tick_durations else None
    print()
    print(
        f"ran {len(tick_durations)} ticks in {elapsed:.1f}s "
        f"({len(tick_durations) / elapsed:.2f} ticks/sec)"
        if elapsed > 0
        else f"ran {len(tick_durations)} ticks"
    )
    if tick_stat:
        print(
            f"tick: mean {tick_stat['mean_ms']:.1f} ms, median "
            f"{tick_stat['median_ms']:.1f} ms, p95 {tick_stat['p95_ms']:.1f} "
            f"ms, min {tick_stat['min_ms']:.1f} ms, max "
            f"{tick_stat['max_ms']:.1f} ms, errors {tick_errors}"
        )

    print()
    header = (
        f"{'state check':<28}{'calls':>7}{'mean':>9}{'total':>11}"
        f"{'share':>8}{'true':>7}{'err':>5}"
    )
    print(header)
    print("-" * len(header))
    for name, entry in recorder.checks.items():
        mean_ms = entry["total_ms"] / entry["calls"] if entry["calls"] else 0.0
        share = 100.0 * entry["total_ms"] / (elapsed * 1000.0) if elapsed > 0 else 0.0
        print(
            f"{name:<28}{entry['calls']:>7}{mean_ms:>9.1f}"
            f"{entry['total_ms']:>11.1f}{share:>7.1f}%"
            f"{entry['true']:>7}{entry['errors']:>5}"
        )
    print("times in ms; share = fraction of the run spent in that check; "
          "true = calls that found something")

    print()
    actions = dict(recorder.actions)
    # Heals are the Healer pressing the heal key whenever isWounded is true.
    heals = recorder.checks.get("Healer.isWounded", {}).get("true", 0)
    if heals:
        actions["heal"] = heals
    if actions:
        print("actions taken: " + ", ".join(
            f"{name.replace('action:', '')}={count}"
            for name, count in sorted(actions.items())
        ))
    else:
        print("actions taken: none (no target, no loot, nothing to heal)")

    if args.output:
        checks_out = {}
        for name, entry in recorder.checks.items():
            checks_out[name] = {
                "calls": entry["calls"],
                "mean_ms": round(
                    entry["total_ms"] / entry["calls"], 1
                ) if entry["calls"] else 0.0,
                "total_ms": round(entry["total_ms"], 1),
                "true": entry["true"],
                "errors": entry["errors"],
            }
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "environment": environment,
                    "mode": "play",
                    "duration_s": args.duration,
                    "elapsed_s": round(elapsed, 1),
                    "ticks": tick_stat,
                    "checks": checks_out,
                    "actions": actions,
                },
                f,
                indent=2,
            )
        print(f"results written to {args.output}")
    return 0


def main():
    parser = argparse.ArgumentParser(
        description="Benchmark the KleberTibiaBot image locator."
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=10,
        help="timed runs per operation (default: 10, plus one warmup run)",
    )
    parser.add_argument(
        "--server",
        default=Config.getServer(),
        help="server whose templates to use (default: %(default)s)",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=Config.getMonitor(),
        help="monitor to screenshot (default: %(default)s)",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="optional JSON file to write the results to",
    )
    parser.add_argument(
        "--play",
        action="store_true",
        help="playable mode: run the bot for --duration seconds and time "
        "the decision-loop state checks (issue #22)",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=60,
        help="play-mode run length in seconds (default: 60)",
    )
    args = parser.parse_args()

    if args.iterations < 1:
        print("--iterations must be at least 1")
        return 2
    if args.play and args.duration < 1:
        print("--duration must be at least 1")
        return 2

    try:
        Config.setServer(args.server)
    except ValueError as e:
        print(e)
        return 2
    try:
        Config.setMonitor(args.monitor)
    except ValueError as e:
        print(e)
        return 2
    Dir.setServer(Config.getServer())

    os.makedirs(Dir.SESSION, exist_ok=True)
    os.makedirs(Dir.TEMP, exist_ok=True)

    environment = {
        "server": Config.getServer(),
        "monitor": Config.getMonitor(),
        "monitor_rect": {
            "x": Config.getMonitorX(),
            "y": Config.getMonitorY(),
            "width": Config.getMonitorWidth(),
            "height": Config.getMonitorHeight(),
        },
        "iterations": args.iterations,
        "template_folder": f"images/{Config.getServer()}",
    }
    if args.play:
        return _run_play(args, environment)

    print("image locator benchmark")
    print(
        f"server={environment['server']} monitor={environment['monitor']} "
        f"rect={environment['monitor_rect']} iterations={args.iterations}"
    )

    interface = Dir.INTERFACE
    operations = [("screenshot", ImageLocator.screenshot)]

    health_files = sorted(Dir.getFiles(Dir.HEALTH))
    if health_files:
        first_health = health_files[0]
        operations.append(
            (
                "get_pos health_bar",
                lambda: ImageLocator.get_pos(first_health),
            )
        )
    else:
        print("note: no health templates found, skipping get_pos health_bar")

    for name in (
        "local_chat",
        "store_button1",
        "map_controls",
        "stop_button",
        "empty_ring_slot",
        "battle_window_title",
    ):
        path = f"{interface}/{name}.png"
        if os.path.exists(path):
            operations.append(
                (f"get_pos {name}", lambda p=path: ImageLocator.get_pos(p))
            )
        else:
            print(f"note: template missing, skipping get_pos {name}: {path}")

    battle_header = f"{interface}/battle_window_title.png"
    battle_footer = f"{interface}/window_footer.png"
    if os.path.exists(battle_header):
        operations.append(
            (
                "get_all_pos battle_window_title",
                lambda: ImageLocator.get_all_pos(battle_header),
            )
        )
    if os.path.exists(battle_header) and os.path.exists(battle_footer):
        operations.append(
            (
                "locate_window battle",
                lambda: ImageLocator.locate_window(battle_header, battle_footer),
            )
        )

    for name, fn in (
        ("locateHealthBar", GameUI.locateHealthBar),
        ("locateGameWindow", GameUI.locateGameWindow),
        ("locateBattleWindow", GameUI.locateBattleWindow),
        ("locateStatsWindow", GameUI.locateStatsWindow),
        ("locateRingSlot", GameUI.locateRingSlot),
        ("locateMap", GameUI.locateMap),
    ):
        operations.append((name, fn))

    results = {}
    for name, fn in operations:
        durations, matches, errors = _time_operation(fn, args.iterations)
        results[name] = _stats(durations, matches, errors)

    print()
    _print_table(results)

    setup_names = (
        "locateHealthBar",
        "locateGameWindow",
        "locateBattleWindow",
        "locateStatsWindow",
        "locateRingSlot",
        "locateMap",
    )
    setup_ms = sum(results[n]["mean_ms"] for n in setup_names if n in results)
    print()
    print(f"setup cycle (sum of locate* means): {setup_ms:.1f} ms")
    if setup_ms > 0:
        print(f"setup cycles per second: {1000.0 / setup_ms:.2f}")

    total_matches = sum(stat["matches"] for stat in results.values())
    if total_matches == 0:
        print(
            "note: nothing matched anything — the Tibia client was probably "
            "not visible on the selected server/monitor. Timings are still "
            "valid (screenshot + match cost), but run again with the client "
            "open and logged in for match rates."
        )

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "environment": environment,
                    "operations": results,
                    "setup_cycle_ms": round(setup_ms, 1),
                },
                f,
                indent=2,
            )
        print(f"results written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
