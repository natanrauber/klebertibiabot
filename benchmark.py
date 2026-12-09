"""Benchmark the image locator (klebertibiabot issue #16).

Measures, on the real screen, how long the bot's image-location work takes:

  - a full-monitor screenshot
  - ImageLocator.get_pos() for one template (the per-call cost the bot pays)
  - ImageLocator.get_all_pos() for a template with many matches
  - ImageLocator.locate_window() (battle window: header + footer scan)
  - each GameUI.locate* method end to end
  - a "setup cycle": the locates the bot runs when setting up

Run it from the repo root, with the Tibia client open and logged in, on the
server and monitor the bot is configured for:

    python benchmark.py [--iterations N] [--server Tibia.com|Pagodera]
                        [--monitor N] [--output results.json]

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
    args = parser.parse_args()

    if args.iterations < 1:
        print("--iterations must be at least 1")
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
