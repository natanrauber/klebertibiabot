# KleberTibiaBot benchmark

`benchmark.py` times the bot on the real screen. It has two modes:

- **Image locator** (default): the part of the bot that finds UI elements on
  screen. It is the baseline for issue #16 (performance benchmark) and the
  starting point for issue #20 (100x performance improvement).
- **Decision loop** (`--play`): the bot actually plays for a minute while the
  state checks that drive every decision are timed. See
  [Playable decision-loop benchmark](#playable-decision-loop-benchmark).
  It is the baseline for issue #22.

## What it measures

One untimed warmup run per operation, then N timed iterations (default 10) of:

- `screenshot` — taking a screenshot of the selected monitor.
- `get_pos <template>` / `get_all_pos <template>` — finding one / all matches
  of a template image (health bar, local chat, store button, map controls,
  stop button, battle window title, and `empty_ring_slot` when that template
  exists for the selected server).
- `locate_window battle` — finding the battle window.
- `locateHealthBar`, `locateGameWindow`, `locateBattleWindow`,
  `locateStatsWindow`, `locateRingSlot`, `locateMap` — the `GameUI.locate*`
  methods used by the bot's setup.

Each operation reports `n`, `mean`, `median`, `p95`, `min`, `max`, `match`
(calls that found something) and `err`, in milliseconds. `setup cycle` is the
sum of the six `locate*` means, plus how many setup cycles fit in one second.

## How to run it

The easiest way is `benchmark.ps1`. It mirrors `run1.ps1`: it clones the
benchmark branch to a temporary folder, installs dependencies, runs the
benchmark and deletes the temporary folder afterwards. No local clone needed.
The Tibia client must be open and logged in on the selected server first.

Tibia.com (default, 10 iterations, monitor 0):

```powershell
(irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/benchmark-play-mode/benchmark.ps1) | iex
```

Pagodera:

```powershell
(irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/benchmark-play-mode/benchmark.ps1) -replace '"Tibia.com"','"Pagodera"' | iex
```

Or save `benchmark.ps1`, edit the settings at the top of the script
(`$Server`, `$Iterations`, `$Monitor`, `$Output`), and run it as a file:

```powershell
.\benchmark.ps1
```

The settings are plain variables at the top of the script (like `run1.ps1`),
not parameters, so the script also works when piped to `iex`.

From a local clone, run `benchmark.py` directly:

```bash
python benchmark.py [--iterations N] [--server Tibia.com|Pagodera] [--monitor N] [--output results.json]
```

## Playable decision-loop benchmark

`--play` runs the bot's real decision loop (`executeAction`) for a minute
(default 60s, `--duration`) with the client open and logged in, actually
playing, while timing the state checks that drive every decision. This is
the part that matters most for #20: checking the current state of the game
and taking actions based on it.

**The bot WILL play.** It attacks, loots, walks and heals for the duration.
Only those four modules are enabled (no Drop/Destroy, no stats modules), and
no hunt/waypoints are needed — walk is measured as a check only. Press
Ctrl+C to stop early; the bot is paused again afterwards so its worker
threads stop.

What it measures, per run:

- `hasTarget` / `isAttacking` — the attack state checks, called on every
  decision cycle. `hasTarget` is one pixel read; `isAttacking` loops over the
  battle window in 20px steps reading one pixel per row.
- `Healer.isWounded` — the Healer thread's health check, every 0.5s.
- `WindowManager.isActive` / `activate` — the window checks at the top of
  every decision cycle and on every key/mouse op.
- `tick` — one full `executeAction()` decision cycle (mean, median, p95,
  min, max, errors).
- `actions taken` — how many attacks, loots, walks and heals happened.

Each state check reports `calls`, `mean`, `total`, `share` (fraction of the
run spent in that check), `true` (calls that found something) and `err`.
The cheap flag reads (`hasLoot`, `walkOnCooldown`, `isAttackEnabled`) are
internal bookkeeping, not screen reads, so they are not timed.

Run it on Pagodera with `benchmark.ps1` (set `$Play = $true` in the script,
or use the one-liner). Use `.Replace()` (literal text), not `-replace`,
because `-replace` treats `$` as a regex anchor and would never match
`$Play = $false`:

```powershell
(irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/benchmark-play-mode/benchmark.ps1).Replace('"Tibia.com"','"Pagodera"').Replace('$Play = $false','$Play = $true') | iex
```

From a local clone:

```bash
python benchmark.py --play [--duration 60] [--server Tibia.com|Pagodera] [--monitor N] [--output results.json]
```

If the setup locates fail (battle window / health bar not found), the run
aborts with a clear message — the client was probably not open, not logged
in, or on the wrong server.

## How to read the output

- `match` is the important column. If the in-game locates (`health_bar`,
  `local_chat`, `battle_window_title`, `locateHealthBar`, `locateGameWindow`,
  `locateBattleWindow`, `locateMap`, `locateRingSlot`) show 0 matches, the
  benchmark did not see the logged-in game UI. That usually means the wrong
  server was selected (templates are per-server) or the character was not
  logged in. The timings are still valid as screenshot-plus-match cost, but
  they are not a baseline for the real setup.
- `locateHealthBar` and `locateGameWindow` call `get_pos` repeatedly, each
  taking a fresh screenshot, so they dominate the setup cycle. A match returns
  early, so they are much faster when the template is actually found than
  when it is not.

## Baseline (Pagodera, 2026-12-09)

Clean run on Windows, client open and logged in on Pagodera, 10 iterations,
every operation matched 10/10. Setup cycle **1161.4 ms (0.86/sec)**.

| operation | mean (ms) |
|---|---|
| screenshot | 33.0 |
| get_pos health_bar | 99.6 |
| get_pos local_chat | 105.2 |
| get_pos store_button1 | 96.3 |
| get_pos map_controls | 119.9 |
| get_pos stop_button | 129.4 |
| get_pos empty_ring_slot | 103.7 |
| get_pos battle_window_title | 108.8 |
| get_all_pos battle_window_title | 106.0 |
| locate_window battle | 194.4 |
| locateHealthBar | 136.4 |
| locateGameWindow | 334.4 |
| locateBattleWindow | 232.1 |
| locateStatsWindow | 145.2 |
| locateRingSlot | 130.8 |
| locateMap | 182.5 |

For comparison, the same run with the wrong server selected (Tibia.com
templates while playing Pagodera) gave a 1335.9 ms setup cycle with only the
stop button / stats window matching, and a run under Xvfb on a Linux VM with
no client at all gave 1704.7 ms.

## Known gaps

- `images/Tibia.com/interface/empty_ring_slot.png` does not exist (only under
  `images/pagodera/interface/`), so `locateRingSlot()` can never match on
  Tibia.com and is skipped there. The Ring module needs that template on
  Tibia.com.
- After this PR merges, the branch in the one-liners above becomes `master`
  (and `benchmark.ps1`'s default `$BranchOrTag` should move to `master` too).
  The old `feature/performance-benchmark` branch still exists, so its
  one-liners keep working until it is deleted.
