# Kleber Tibia Bot

<p align="center">
  <img src="avatar/kleber-transparent.png" alt="Kleber, the medieval rat" width="300">
</p>

![System](https://img.shields.io/badge/windows-blue.svg)
![Repo size](https://img.shields.io/github/repo-size/natanrauber/klebertibiabot)
[![License](https://img.shields.io/github/license/natanrauber/klebertibiabot)](https://github.com/natanrauber/klebertibiabot/blob/master/LICENSE)
[![Python 3.12.6](https://img.shields.io/badge/python-3.12.6-blue.svg)](https://www.python.org/downloads/release/python-3126/)

Kleber is a Windows bot for Tibia and Pagodera. It sees the game through
screenshots or the OBS Virtual Camera, finds interface elements and items with
OpenCV template matching, and acts with normal keyboard and mouse input. It
does not read game memory, inject code, or hook the client.

> **Branch note:** this README documents `feature/obs-virtual-camera`, the
> branch that adds OBS Virtual Camera capture for official Tibia.com (where
> BattlEye blacks out normal screenshots). The run commands below fetch this
> branch. On `master`, drop the `.Replace(...)` part.

## Features

- **Walk** — follows waypoint routes on the minimap, including stairs, holes,
  ladders, rope spots, and `enable_attack` / `disable_attack` markers.
- **Attack** — targets creatures from the battle list and retargets as they die.
- **Strike** — casts a strike spell while attacking, on a 1-second cooldown.
- **Heal** — presses the heal hotkey when the health bar drops.
- **Loot** — loots after every kill: `Alt+Q` quick loot on Tibia.com,
  `Alt`+click over the 9 SQMs around the character on Pagodera.
- **Drop** — drags blacklisted items out of the selected container.
- **Eat** — uses food when the hungry status icon appears.
- **Ring** — re-equips a ring when the ring slot is empty.
- **Utura / Haste** — recasts when the status icon disappears.
- **Disconnect safety** — pauses everything when the connection drops or the
  character logs out; never clicks the "Connection lost" dialog's Ok button
  and never tries to reconnect. Resumes automatically after you log back in.
- **Resource monitor** — logs RSS/CPU every 30s and auto-pauses (with a 1s
  auto-resume) on sustained resource spikes instead of crashing.
- **Global Pause key** — the keyboard Pause key toggles pause/resume even
  while Tibia is focused.

## Requirements

- Windows, with the Tibia (or Pagodera) client open and logged in.
- Python 3.12 (the PowerShell methods below install the dependencies).
- Git (used by the PowerShell methods to clone into a temp folder).
- For Tibia.com: OBS Studio with Game Capture + Virtual Camera (see
  [OBS setup](#obs-setup-tibiacom)).
- The bot requests administrator rights on startup (needed for global input).

Tested geometry: 1366×768 monitor, Tibia client area 1020×736, bot window in
the free strip beside the client. Other sizes may work, but the image
templates are pixel-exact, so the client layout must match
`images/<server>/required_setup.png`.

## How to run

### Method 1 — PowerShell (recommended)

Open PowerShell or Terminal (not CMD), paste, and press Enter:

```powershell
(irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/obs-virtual-camera/run1.ps1).Replace('"master"','"feature/obs-virtual-camera"') | iex
```

- `irm` (Invoke-RestMethod) fetches the script; `iex` (Invoke-Expression) runs it.
- `.Replace('"master"','"feature/obs-virtual-camera"')` swaps the branch the
  script clones, so it runs this branch instead of `master`.
- The script clones the repo to `$env:TEMP\kleber`, installs
  `requirements.txt`, runs the bot, and deletes the temp folder when it exits.
  Nothing stays cloned on your machine.

### Method 2 — PowerShell, compiled

Same flow, but compiles the bot to a one-file `.exe` with PyInstaller first
(`run2.ps1` + `compiler.py`):

```powershell
(irm https://raw.githubusercontent.com/natanrauber/klebertibiabot/feature/obs-virtual-camera/run2.ps1).Replace('"master"','"feature/obs-virtual-camera"') | iex
```

### Method 3 — Traditional

Clone or download the repository, install dependencies, and run:

```powershell
python -m pip install -r .\requirements.txt
python .\runner.py
```

Dependencies (`requirements.txt`): numpy, opencv-python, Pillow, pyautogui,
pynput, pyscreeze, pywin32, screeninfo.

## OBS setup (Tibia.com)

On official Tibia.com, BattlEye excludes the game window from screenshots, so
**Screen** capture sees black. OBS Game Capture is not blocked, and Kleber
reads the game from the OBS Virtual Camera instead:

1. In OBS, create a scene (e.g. `Kleber`) with a **Game Capture** source
   pointed at the Tibia client, showing the full client area at native size
   (1020×736 in the tested setup — no scaling, no cropping).
2. Set **Settings → Video → Base/Output resolution** to the client-area size
   so the virtual camera delivers native-resolution frames. Scaled frames
   blur the pixel-art UI and template matching fails.
3. Start the **Virtual Camera** (Source: the scene).
4. In Kleber, set **Server: Tibia.com**, **Capture: OBS Virtual Camera**.
   The bot probes the camera immediately and logs the backend, frame size,
   and client area. If the probe fails, it does **not** fall back to screen
   capture — fix OBS and re-select the source to retry.
5. **Camera** is the video-device index (default `0`). If you have a webcam,
   OBS is usually `1`. Type the index and press Enter; the bot re-probes.

Notes:

- The bot requests 15 fps from the camera; that is plenty for its tick rate
  and keeps CPU down.
- If OBS stops delivering frames, actions pause and retry automatically;
  they resume when frames return. No screen-capture fallback, ever, while
  OBS is selected.
- On Pagodera there is no BattlEye, so **Capture: Screen** works and OBS is
  not needed.

## Configuring the bot

Everything is configured in the GUI. Start paused, set things up, enable the
modules you want, then press **Resume**.

### Top controls

| Control | What it does |
| --- | --- |
| **Resume / Running** | Starts the main loop. |
| **Pause / Paused** | Pauses everything immediately — no action runs after PAUSED. Also toggled by the global **Pause** key. |
| **Reload** | Re-locates every enabled module's interface element (battle window, map, health bar, containers…). Use after moving/resizing the client or switching server/monitor/capture. A module that cannot be located is switched off, the bot stays open. |
| **Server** | `Tibia.com` or `Pagodera`. Switches the image templates (`images/Tibia.com/…` vs `images/pagodera/…`), resets all modules, hunt, and container. Can be switched mid-run (pause first). |
| **Monitor** | Which monitor the bot captures/clicks on (0 = first). |
| **Capture** | `Screen` (screenshots) or `OBS Virtual Camera`. See OBS setup above. |
| **Camera** | OBS Virtual Camera device index. Enter/FocusOut applies and re-probes. |

### Modules

Enable only what you need; each checkbox locates its interface element when
switched on and turns itself back off if it cannot find it.

| Module | Needs | Hotkey (in game) | Behavior |
| --- | --- | --- | --- |
| **Walk** | Waypoints selected | — (mouse clicks on minimap; rope `F5`) | Clicks the next waypoint on the minimap; holds position while a target is being attacked or loot is pending. |
| **Loot** | Game window located | Tibia.com: `Alt+Q`; Pagodera: `Alt`+click | Loots after each kill (detected from battle-list HP bars, even when the client auto-retargets). |
| **Drop** | Container selected | — (drag and drop) | Drags items matching `images/<server>/blacklist/` from the container to the character's SQM. |
| **Heal [F1]** | Health bar located | `F1` | Presses heal when the bar matches the low-health templates (green2/yellow/red). |
| **Attack** | Battle window located | `Space` (attack next) | Attacks the first creature in the battle list; retargets on death. |
| **Strike [F5]** | Attack on | `F5` | Casts strike while attacking, max once per second. |
| **Eat [F9]** | Stats window + container | `F9` | Uses food when the hungry icon shows. Put food on `F9`. |
| **Ring [F10]** | Ring slot located | `F10` | Re-equips when the ring slot is empty. Put the ring on `F10`. |
| **Utura [F11]** | Stats window | `F11` | Recasts utura when its icon disappears. |
| **Haste [F12]** | Stats window | `F12` | Recasts haste when its icon disappears. |

Hotkeys are constants at the top of `lib/config.py` (`HEAL_KEY`,
`FOOD_KEY`, …). Change them there and make the in-game hotkeys match.

### Waypoints (hunts)

The **Waypoints** dropdown lists the folders in
`images/<server>/waypoints/`. Shipped hunts: Cave Rats, FL Cemetery,
FL Mino Hell, FL Poison Spider, FL Troll Mountain, Mino Hell, PS Cave,
Secret Spider Lair, Trolls, icons.

Each hunt folder holds one minimap screenshot per waypoint, named in order
(`01.png`, `02.png`, …). The bot clicks them in filename order and loops.
Special names change behavior when reached:

- `stairs…` / `hole…` — reached when the marker leaves the minimap.
- `ladder…` — clicks the character's SQM to use the ladder.
- `ropespot…` — presses the rope hotkey (`F5`) and clicks the character's SQM.
- `enable_attack…` / `disable_attack…` — toggles attacking for that stretch
  (e.g. walking through town).

To make your own hunt: create a folder under `images/<server>/waypoints/`,
screenshot each minimap position as a small PNG in walking order, restart or
re-select to refresh the list. Walk cannot be enabled until a hunt is
selected.

### Container

The **Container** dropdown lists `images/<server>/containers/`
(`Backpack`, `Shopping Bag`). Select the container type you keep open in
game; Drop (and Eat's container check) locate its window by that header
image. Drop cannot be enabled until a container is selected.

### Blacklist (Drop)

Every PNG in `images/<server>/blacklist/` is an item template the cleaner
drags out of the container (50 shipped: arrows, axes, helmets, shields,
rope, shovel, …). Add a screenshot of an item to drop it too; delete the
file to keep the item. Two cleaner threads split the list; a changed
container is rescanned within ~250 ms, with a 1s settle after each drop.

### Food, heal, and status templates

- `images/<server>/food/` — food item templates.
- `images/<server>/heal/` — health-bar states (`health_green1/2`,
  `health_yellow`, `health_red1/2`).
- `images/<server>/interface/` — battle window, map controls, local chat,
  store buttons, status icons (`stat_hungry`, `stat_haste`, `stat_utura`),
  empty ring slot, and the exact `connection_lost.png` dialog per server.
- `images/<server>/destroy/` — furniture templates for the (currently
  disabled) unstuck/destroy behavior.
- `images/session/` and `images/temp/` — runtime crops the bot saves while
  locating elements. The **Session folder** button opens the former;
  **Copy logs** copies the console log to the clipboard.

If your client layout differs, re-screenshot the templates at native
resolution — matching is pixel-exact.

## Safety behavior

- **Pause is authoritative.** Button, Pause key, disconnect, capture outage,
  or resource spike: once paused, no module clicks or presses keys, and
  worker threads (healer, stats, cleaners) re-check before every action.
- **Disconnects:** if the "Connection lost" dialog appears, or the game
  interface anchors vanish (logout/loading), everything pauses. The bot
  never clicks Ok and never reconnects — you dismiss the dialog and log
  back in; the bot notices the interface, re-locates it, and resumes.
- **OBS outage:** no frame = pause and retry; never a black screen-capture
  fallback.
- **Resource spikes:** RSS/CPU are sampled every 5s and logged every 30s.
  A sustained spike (RSS +150 MB **and** 2× baseline, +50%/+100 MB vs the
  recent average, or CPU ≥90% of one core for 30s) auto-pauses for 1s and
  auto-resumes, so the character is not left undefended. A manual
  Pause/Resume cancels the pending auto-resume. Thresholds live at the top
  of `lib/utils/resources.py`.
- **Daily close:** the bot closes itself at the next 06:00.
- **Crash log:** unhandled exceptions are written to a crash log; its path
  is printed in the console at startup.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| Everything black / nothing located on Tibia.com | BattlEye blocks screenshots. Use OBS Virtual Camera capture (above). |
| `OBS Virtual Camera unavailable` | Virtual Camera not started, wrong **Camera** index (webcam?), or scene not showing the game. Fix and re-select the capture source to re-probe. |
| Frame size ≠ client area in the log | Set OBS Base/Output resolution to the client-area size; scaled frames break template matching. |
| A module turns itself off when enabled | Its interface element was not found. Check the client layout against `required_setup.png`, then **Reload**. |
| Walk will not enable | Select **Waypoints** first. |
| Drop will not enable | Select **Container** first, and keep that container open in game. |
| Bot pauses by itself | Read the console: disconnect, OBS outage, or resource spike — each logs its reason. |
| High CPU | Normal bursts reach 90–134% of one core while attacking/walking. Sustained saturation auto-pauses; check `Slow tick` lines to see which module is slow. |
| Window in the wrong place | Layout is applied once at startup, filling the strip beside Tibia. Restart the bot to re-apply; Reload never moves it. |

## Project layout

```
main.py            entry point (requests admin, starts GUI)
runner.py          runs main.py (traditional method)
compiler.py        PyInstaller one-file build (run2.ps1)
run1.ps1 / run2.ps1  temp-clone launchers (run / compile+run)
lib/config.py      hotkeys, server/capture/monitor state, module toggles
lib/action.py      per-tick priority: loot > attack/strike > walk
lib/main_loop.py   main loop + slow-tick logging
lib/modules/       attack, walk, loot, clean (drop), heal, strike,
                   food, ring, utura, haste, stats_worker, unstuck
lib/utils/         GUI, OBS capture, image locator, interface anchors,
                   session/disconnect detection, resources, keyboard/mouse
images/<server>/   templates: interface, waypoints, containers,
                   blacklist, food, heal, destroy
test/              pytest suite
```

## Development

[![pytest 8.2.0](https://img.shields.io/badge/pytest-8.2.0-blue.svg)](https://pypi.org/project/pytest/8.2.0/)
[![pipreqs 0.5.0](https://img.shields.io/badge/pipreqs-0.5.0-blue.svg)](https://pypi.org/project/pipreqs/0.5.0/)

```powershell
python -m pytest
```

Note: `UNSTUCK_ENABLED = False` in `lib/modules/walk.py` — the unstuck
behavior (stack/destroy items, rope-all) is disabled until revisited.
