import datetime as dt
import os
import sys
import threading
import tkinter as tk
from ctypes import Structure, byref, c_int, c_long, sizeof, windll
from tkinter import StringVar, ttk

from lib.config import (
    CAPTURE_SOURCE_LABELS,
    FOOD_KEY,
    HASTE_KEY,
    HEAL_KEY,
    RING_KEY,
    STRIKE_KEY,
    UTURA_KEY,
    Config,
)
from lib.main_loop import main_loop
from lib.modules.attack import disable_attack, enable_attack, setupAttack
from lib.modules.walk import getHuntList, setHunt
from lib.setup import setup
from lib.uid import uid
from lib.utils import crash, log, resources, watchdog
from lib.utils.pause_hotkey import PauseHotkey
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.folder_manager import FolderManager
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.session import reset_session_state
from lib.utils.status import Status
from lib.utils.ui_layout import Rect, expand_client_to_window, free_strip
from lib.utils.window_manager import WindowManager


class _WinRect(Structure):
    _fields_ = [
        ("left", c_long),
        ("top", c_long),
        ("right", c_long),
        ("bottom", c_long),
    ]


class GUIManager:

    @staticmethod
    def _dropdown(parent, variable, values, command):
        """Readonly combobox dropdown, text left-aligned.

        ttk.OptionMenu (Menubutton) centers its text and has no
        anchor option, so long values clipped on both sides at
        strip width. A readonly Combobox left-aligns natively
        and keeps the arrow clear of the text."""
        # width=2: requested size stays tiny so grid weights, not
        # the combobox's 20-char default, decide column widths
        # (a weight-0 monitor combobox otherwise eats the row).
        box = ttk.Combobox(
            parent,
            textvariable=variable,
            values=values,
            state="readonly",
            width=2,
        )
        box.bind(
            "<<ComboboxSelected>>",
            lambda _event: command(variable.get()),
        )
        return box

    def __init__(self):
        # Layout is applied at startup only; reload/server/monitor
        # switches preserve geometry. reload() can fire from
        # __init__ before widgets exist, hence the ready flag.
        self._layout_ready = False
        # root
        # own taskbar identity, else Windows shows the python.exe icon
        try:
            windll.shell32.SetCurrentProcessExplicitAppUserModelID("natanrauber.kleber")
        except Exception:
            pass
        self.rootWindow = tk.Tk()
        self.rootWindow.report_callback_exception = (
            crash.report_callback_exception
        )
        _base = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(__file__), "..", ".."))
        _icon_dir = os.path.join(_base, "avatar")
        try:
            self.rootWindow.iconbitmap(default=os.path.join(_icon_dir, "kleber-icon.ico"))
        except Exception:
            try:
                self._icon = tk.PhotoImage(
                    file=os.path.join(_icon_dir, "kleber-icon-256.png")
                )
                self.rootWindow.iconphoto(True, self._icon)
            except Exception:
                pass
        self.rootWindow.attributes(  # type: ignore
            "-topmost",
            not self.rootWindow.attributes("-topmost"),  # type: ignore
        )
        self.frame = ttk.Frame(self.rootWindow, style="Custom.TFrame")
        self.buttons_frame = ttk.Frame(self.frame, style="Custom.TFrame")
        self.button_resume = ttk.Button(
            self.buttons_frame,
            text="Resume",
            command=self.resume,
            state=tk.NORMAL,
            style="Resume.TButton",
        )

        # buttons
        self.button_separator1 = ttk.Frame(
            self.buttons_frame, height=8, width=13, style="Custom.TFrame"
        )
        self.button_pause = ttk.Button(
            self.buttons_frame,
            text="Paused",
            command=self.pause,
            state=tk.DISABLED,
            style="Pause.TButton",
        )
        self.button_separator2 = ttk.Frame(
            self.buttons_frame, height=8, width=13, style="Custom.TFrame"
        )
        self.button_reload = ttk.Button(
            self.buttons_frame,
            text="Reload",
            command=self.reload,
            state=tk.NORMAL,
            style="Reload.TButton",
        )

        # checkboxes
        self.option_vars: list[tk.BooleanVar] = []
        for _ in range(100):
            option_var = tk.BooleanVar()
            option_var.set(False)
            self.option_vars.append(option_var)
        self.checkbox_separator1 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.checkbox_frame1 = ttk.Frame(self.frame, style="Custom.TFrame")
        # Server/monitor and capture/camera are paired rows: the
        # left pair (Server/Capture) takes 3/5 of the row width,
        # the right pair (Monitor/Camera) 2/5 (see pair_row in
        # configure_widgets). Each pair is its own group frame so
        # the split is exact regardless of label/control sizes.
        self.server_group = ttk.Frame(
            self.checkbox_frame1, style="Custom.TFrame"
        )
        self.monitor_group = ttk.Frame(
            self.checkbox_frame1, style="Custom.TFrame"
        )
        # Label + value-only dropdowns: the old "Server: Tibia.com"
        # prefixed values, centered in half-width columns, clipped
        # on both sides at strip width. Handlers still strip the
        # prefix, so value-only labels are compatible. Fixed label
        # width (8 chars = "Monitor:"/"Capture:") aligns the
        # dropdowns vertically across the two paired rows.
        self.label_server = ttk.Label(
            self.server_group, text="Server:", width=8, style="Custom.TLabel"
        )
        self.selected_server = tk.StringVar(self.server_group)
        self.selected_server.set(Config.getServer())
        self.dropdown_server = self._dropdown(
            self.server_group,
            self.selected_server,
            [v.removeprefix("Server: ") for v in Config.getServerList()],
            self.selectServer,
        )
        self.label_monitor = ttk.Label(
            self.monitor_group, text="Monitor:", width=8, style="Custom.TLabel"
        )
        self.selected_monitor = tk.StringVar(self.monitor_group)
        self.selected_monitor.set(str(Config.getMonitor()))
        self.dropdown_monitor = self._dropdown(
            self.monitor_group,
            self.selected_monitor,
            [
                v.removeprefix("Monitor: ")
                for v in Config.getMonitorList()
            ],
            self.selectMonitor,
        )
        # Capture source (issue #27): "Screen" is the BitBlt path used
        # on Pagodera; "OBS Virtual Camera" reads the game from OBS on
        # official Tibia.com, where BattlEye blacks out screenshots.
        self.capture_separator = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.capture_frame = ttk.Frame(self.frame, style="Custom.TFrame")
        self.capture_group = ttk.Frame(
            self.capture_frame, style="Custom.TFrame"
        )
        self.camera_group = ttk.Frame(
            self.capture_frame, style="Custom.TFrame"
        )
        self.label_capture = ttk.Label(
            self.capture_group, text="Capture:", width=8, style="Custom.TLabel"
        )
        self.selected_capture = tk.StringVar(self.capture_group)
        self.selected_capture.set(Config.getCaptureSourceLabel())
        self.dropdown_capture = self._dropdown(
            self.capture_group,
            self.selected_capture,
            [
                v.removeprefix("Capture: ")
                for v in Config.getCaptureSourceList()
            ],
            self.selectCapture,
        )
        self.obs_camera_label = ttk.Label(
            self.camera_group, text="Camera:", width=8, style="Custom.TLabel"
        )
        self.obs_camera_var = tk.StringVar(self.camera_group)
        self.obs_camera_var.set(str(Config.getObsCameraIndex()))
        # width=2 like the dropdowns: the 2/5 group width, not the
        # entry's requested size, decides how wide it renders.
        self.entry_obs_camera = ttk.Entry(
            self.camera_group, textvariable=self.obs_camera_var, width=2
        )
        self.entry_obs_camera.bind("<Return>", self._onObsCameraIndex)
        self.entry_obs_camera.bind("<FocusOut>", self._onObsCameraIndex)
        self.checkbox_separator2 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.checkbox_frame2 = ttk.Frame(self.frame, style="Custom.TFrame")
        self.checkbox_walk = ttk.Checkbutton(
            self.checkbox_frame2,
            text="Walk",
            variable=self.option_vars[1],
            style="Custom.TCheckbutton",
            command=self.toggleWalk,
        )
        self.checkbox_loot = ttk.Checkbutton(
            self.checkbox_frame2,
            text="Loot",
            variable=self.option_vars[2],
            style="Custom.TCheckbutton",
            command=self.toggleLoot,
        )
        self.checkbox_drop = ttk.Checkbutton(
            self.checkbox_frame2,
            text="Drop",
            variable=self.option_vars[3],
            style="Custom.TCheckbutton",
            command=self.toggleDrop,
        )
        self.checkbox_separator3 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.checkbox_frame3 = ttk.Frame(self.frame, style="Custom.TFrame")
        self.checkbox_heal = ttk.Checkbutton(
            self.checkbox_frame3,
            text=f"Heal [{HEAL_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[4],
            style="Custom.TCheckbutton",
            command=self.toggleHeal,
        )
        self.checkbox_attack = ttk.Checkbutton(
            self.checkbox_frame3,
            text="Attack",
            variable=self.option_vars[5],
            style="Custom.TCheckbutton",
            command=self.toggleAttack,
        )
        self.checkbox_strike = ttk.Checkbutton(
            self.checkbox_frame3,
            text=f"Strike [{STRIKE_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[6],
            style="Custom.TCheckbutton",
            command=self.toggleStrike,
        )
        self.checkbox_separator4 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.checkbox_frame4 = ttk.Frame(self.frame, style="Custom.TFrame")
        self.checkbox_eat = ttk.Checkbutton(
            self.checkbox_frame4,
            text=f"Eat [{FOOD_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[7],
            style="Custom.TCheckbutton",
            command=self.toggleEat,
        )
        self.checkbox_ring = ttk.Checkbutton(
            self.checkbox_frame4,
            text=f"Ring [{RING_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[8],
            style="Custom.TCheckbutton",
            command=self.toggleRing,
        )
        self.checkbox_utura = ttk.Checkbutton(
            self.checkbox_frame4,
            text=f"Utura [{UTURA_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[9],
            style="Custom.TCheckbutton",
            command=self.toggleUtura,
        )
        # Haste gets its own frame + separator like every other
        # checkbox row: sharing checkbox_frame4 made its row
        # shorter (no 10px separator above it).
        self.checkbox_separator5 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.checkbox_frame5 = ttk.Frame(self.frame, style="Custom.TFrame")
        self.checkbox_haste = ttk.Checkbutton(
            self.checkbox_frame5,
            text=f"Haste [{HASTE_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[10],
            style="Custom.TCheckbutton",
            command=self.toggleHaste,
        )

        # dropdowns
        # Waypoints default to empty: no hunt is pre-selected, and
        # Walk cannot be enabled until one is (see toggleWalk).
        self.selected_hunt = tk.StringVar(self.frame)
        self.selected_hunt.set("")
        setHunt("")
        self.dropdown_separator1 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.dropdown_frame = ttk.Frame(self.frame, style="Custom.TFrame")
        self.label_hunt = ttk.Label(
            self.dropdown_frame, text="Waypoints:", style="Custom.TLabel"
        )
        self.dropdown_hunt = self._dropdown(
            self.dropdown_frame,
            self.selected_hunt,
            getHuntList(),
            self.selectHunt,
        )
        # Container defaults to empty too: no container is
        # pre-selected, and Drop cannot be enabled until one is
        # (see toggleDrop).
        self.selected_container = tk.StringVar(self.frame)
        self.selected_container.set("")
        GameUI.setContainer("")
        self.dropdown_separator2 = ttk.Frame(
            self.dropdown_frame, height=10, width=8, style="Custom.TFrame"
        )
        self.label_container = ttk.Label(
            self.dropdown_frame, text="Container:", style="Custom.TLabel"
        )
        self.dropdown_container = self._dropdown(
            self.dropdown_frame,
            self.selected_container,
            GameUI.getContainerList(),
            self.selectContainer,
        )

        # console, with small utility buttons above it: copy the
        # internal terminal logs, open the session folder (setup()
        # no longer opens it on startup).
        self.console_separator = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.console_buttons_frame = ttk.Frame(
            self.frame, style="Custom.TFrame"
        )
        self.button_copy_logs = ttk.Button(
            self.console_buttons_frame,
            text="Copy logs",
            command=self.copy_logs,
        )
        self.button_session_folder = ttk.Button(
            self.console_buttons_frame,
            text="Logs folder",
            command=self.open_session_folder,
        )
        self.console = Console(self.frame)

        # Schedule the close method to be called at the next 6 AM
        now = dt.datetime.now()
        next_6am = now.replace(hour=6, minute=0, second=0, microsecond=0)
        if now >= next_6am:
            next_6am += dt.timedelta(days=1)
        time_to_wait = (next_6am - now).total_seconds() * 1000
        self.rootWindow.after(int(time_to_wait), self.close)

    # --- Watchdog state snapshot/restore -------------------------
    # The watchdog parent restarts this process after a native
    # crash; without a snapshot the new child would come back
    # paused with default server/capture and no modules on.
    _WATCHDOG_MODULES = (
        # (state key, Config getter, option_vars index, toggle)
        ("heal", "getHeal", 4, "toggleHeal"),
        ("attack", "getAttack", 5, "toggleAttack"),
        ("walk", "getWalk", 1, "toggleWalk"),
        ("loot", "getLoot", 2, "toggleLoot"),
        ("drop", "getDrop", 3, "toggleDrop"),
        ("eat", "getEat", 7, "toggleEat"),
        ("ring", "getRing", 8, "toggleRing"),
        ("utura", "getUtura", 9, "toggleUtura"),
        ("haste", "getHaste", 10, "toggleHaste"),
        ("strike", "getStrike", 6, "toggleStrike"),
    )

    def _save_watchdog_state(self):
        if not getattr(self, "_layout_ready", False):
            return
        watchdog.save_state({
            "server": Config.getServer(),
            "monitor": Config.getMonitor(),
            "capture": Config.getCaptureSource(),
            "camera": Config.getObsCameraIndex(),
            "hunt": self.selected_hunt.get(),
            "container": self.selected_container.get(),
            "modules": {key: bool(getattr(Config, getter)())
                        for key, getter, _, _ in self._WATCHDOG_MODULES},
            "running": not Status.is_paused(),
        })

    def _watchdog_tick(self):
        self._save_watchdog_state()
        self.rootWindow.after(5000, self._watchdog_tick)

    def _restore_watchdog_state(self):
        restarts = int(os.environ.get(watchdog.RESTART_ENV, "0") or 0)
        if restarts < 1:
            return
        state = watchdog.load_state()
        if not state:
            Console.log("Watchdog: restarted, no fresh state to restore")
            return
        Console.log(f"Watchdog: restarted after crash "
                    f"(#{restarts}); restoring previous setup")
        try:
            if state.get("server") and state["server"] != Config.getServer():
                self.selected_server.set(state["server"])
                self.selectServer(state["server"])
            if state.get("monitor") is not None \
                    and int(state["monitor"]) != Config.getMonitor():
                self.selected_monitor.set(str(state["monitor"]))
                self.selectMonitor(str(state["monitor"]))
            if state.get("camera") is not None:
                Config.setObsCameraIndex(int(state["camera"]))
                self.obs_camera_var.set(str(state["camera"]))
            if state.get("capture") \
                    and state["capture"] != Config.getCaptureSource():
                label = CAPTURE_SOURCE_LABELS[state["capture"]]
                self.selected_capture.set(label)
                self.selectCapture(label)
            elif state.get("capture") == "obs":
                self._applyCaptureSelection()
            if state.get("hunt"):
                self.selected_hunt.set(state["hunt"])
                self.selectHunt(state["hunt"])
            if state.get("container"):
                self.selected_container.set(state["container"])
                self.selectContainer(state["container"])
            modules = state.get("modules") or {}
            for key, getter, index, toggle in self._WATCHDOG_MODULES:
                if modules.get(key) and not getattr(Config, getter)():
                    self.option_vars[index].set(True)
                    getattr(self, toggle)()
            if state.get("running"):
                self.resume(focus=False)
            else:
                Console.log("Watchdog: setup restored, staying paused")
        except Exception as e:  # noqa: BLE001 - restore never blocks GUI
            Console.log(f"Watchdog: restore failed ({e!r}); "
                        "check the setup before resuming")

    def copy_logs(self):
        text = self.console.get_text()
        self.rootWindow.clipboard_clear()
        self.rootWindow.clipboard_append(text)
        self.rootWindow.update()  # keep clipboard after focus change
        Console.log(f"Logs copied to clipboard ({len(text)} chars)")

    def open_session_folder(self):
        FolderManager.open_folder(log.log_dir())

    def close(self):
        if getattr(self, "_pause_hotkey", None) is not None:
            self._pause_hotkey.stop()
        self.pause()
        self.rootWindow.destroy()
        self.rootWindow.quit()

    def resume(self, focus=True):
        # Buttons first: the GUI must show the default Pause option
        # state even if the stop-actions key press below raises.
        self._auto_resume_token = getattr(self, "_auto_resume_token", 0) + 1
        if focus:
            self.rootWindow.focus()
        self.button_pause.config(state=tk.NORMAL, text="Pause")
        self.button_resume.config(state=tk.DISABLED, text="Running")
        self.button_reload.config(state=tk.DISABLED)
        Status.resume()
        self._save_watchdog_state()
        if focus:
            self.rootWindow.focus()
        # Quick pause/resume: the old loop may not have seen the
        # pause yet and is still alive -- a second loop would
        # double every action and the CPU. Reuse it.
        loop_thread = getattr(self, "_loop_thread", None)
        if loop_thread is None or not loop_thread.is_alive():
            loop_thread = threading.Thread(target=main_loop, daemon=True)
            self._loop_thread = loop_thread
            loop_thread.start()

    def pause(self, focus=True):
        self._auto_resume_token = getattr(self, "_auto_resume_token", 0) + 1
        if focus:
            self.rootWindow.focus()
        self.button_resume.config(state=tk.NORMAL, text="Resume")
        self.button_pause.config(state=tk.DISABLED, text="Paused")
        self.button_reload.config(state=tk.NORMAL)
        Status.pause()  # stops the "main_loop" + stop-actions key
        self._save_watchdog_state()

    def reload(self):
        self.rootWindow.focus()
        Console.log("Reloading...")
        reset_session_state()
        FolderManager.clear_folder(Dir.SESSION)
        Config.logScreenInfo()
        # A failed locate logs the error and returns False; the bot stays
        # open and the affected module is switched off instead of the bot
        # closing itself.
        if Config.getAttack() and not setupAttack():
            disable_attack()
            self._revertModule(
                self.checkbox_attack, self.option_vars[5], Config.setAttack,
                "Attack",
            )
        if Config.getHeal() and not GameUI.locateHealthBar():
            self._revertModule(
                self.checkbox_heal, self.option_vars[4], Config.setHeal, "Heal"
            )
        if Config.getWalk() and not GameUI.locateMap():
            self._revertModule(
                self.checkbox_walk, self.option_vars[1], Config.setWalk, "Walk"
            )
        if (Config.getLoot() or Config.getDrop()) and not GameUI.locateGameWindow():
            if Config.getLoot():
                self._revertModule(
                    self.checkbox_loot, self.option_vars[2], Config.setLoot,
                    "Loot",
                )
            if Config.getDrop():
                self._revertModule(
                    self.checkbox_drop, self.option_vars[3], Config.setDrop,
                    "Drop",
                )
        if (Config.getEat() or Config.getDrop()) and not GameUI.locateDropContainer():
            if Config.getEat():
                self._revertModule(
                    self.checkbox_eat, self.option_vars[7], Config.setEat, "Eat"
                )
            if Config.getDrop():
                self._revertModule(
                    self.checkbox_drop, self.option_vars[3], Config.setDrop,
                    "Drop",
                )
        if Config.anyStat() and not GameUI.locateStatsWindow():
            if Config.getEat():
                self._revertModule(
                    self.checkbox_eat, self.option_vars[7], Config.setEat, "Eat"
                )
            if Config.getHaste():
                self._revertModule(
                    self.checkbox_haste, self.option_vars[10], Config.setHaste,
                    "Haste",
                )
            if Config.getUtura():
                self._revertModule(
                    self.checkbox_utura, self.option_vars[9], Config.setUtura,
                    "Utura",
                )
        if Config.getRing() and not GameUI.locateRingSlot():
            self._revertModule(
                self.checkbox_ring, self.option_vars[8], Config.setRing, "Ring"
            )

        Console.log("Reload complete")
        # Window geometry is applied ONLY at startup (see start()):
        # reload / server switch / monitor switch must preserve
        # the current window position/size exactly as-is.

    # -- window sizing: fill the free strip beside the Tibia window --

    def _monitor_rect(self) -> Rect:
        monitor = Rect(
            Config.getMonitorX(),
            Config.getMonitorY(),
            Config.getMonitorWidth(),
            Config.getMonitorHeight(),
        )
        if Config.getVisibleTaskbar():
            # Visible taskbar eats part of the monitor: use the work
            # area when it belongs to the selected monitor (the API
            # reports the primary monitor's work area).
            try:
                rect = _WinRect()
                # SPI_GETWORKAREA = 0x0030
                if windll.user32.SystemParametersInfoW(
                    0x0030, 0, byref(rect), 0
                ):
                    work = Rect(
                        rect.left,
                        rect.top,
                        rect.right - rect.left,
                        rect.bottom - rect.top,
                    )
                    if (
                        monitor.x <= work.x < monitor.right
                        and monitor.y <= work.y < monitor.bottom
                    ):
                        return work
            except Exception:  # noqa: BLE001 - fall back to monitor
                pass
        return monitor

    def _tibia_rect(self):
        outer = WindowManager.get_window_rect("Tibia -")
        if outer is not None:
            return Rect(*outer)
        client = WindowManager.get_client_rect("Tibia -")
        if client is not None:
            return expand_client_to_window(Rect(*client))
        return None

    def apply_window_layout(self):
        """Size/position the bot window to fill the free strip
        beside the Tibia window exactly (perfect split).

        Called ONLY at startup (initial window creation). Reload,
        server switch and monitor switch never call this, so the
        window position/size is preserved as-is. If the Tibia
        window is not found at startup or leaves no usable strip,
        the default geometry is kept and never snapped later."""
        if not self._layout_ready:
            return
        try:
            monitor = self._monitor_rect()
            tibia = self._tibia_rect()
            strip = free_strip(monitor, tibia)
            if strip is None or tibia is None:
                Console.log(
                    "UI: Tibia window not found or no free strip, "
                    "keeping current window size"
                )
                return
            self._set_outer_geometry(strip)
            Console.log(
                f"UI: bot window {strip.width}x{strip.height} "
                f"at ({strip.x},{strip.y}), "
                f"Tibia window {tibia.width}x{tibia.height} "
                f"at ({tibia.x},{tibia.y}), "
                f"monitor {monitor.width}x{monitor.height}"
            )
        except Exception as e:  # noqa: BLE001 - never break reload
            Console.log(f"UI: layout failed ({e!r}), keeping size")

    def _set_outer_geometry(self, rect: Rect):
        """Set geometry so the OUTER window (frame included) fills
        rect exactly. Tk geometry sizes the client area, so measure
        the decoration delta and compensate."""
        self.rootWindow.geometry(
            f"{rect.width}x{rect.height}+{rect.x}+{rect.y}"
        )
        self.rootWindow.update_idletasks()
        try:
            import win32gui

            hwnd = windll.user32.GetParent(self.rootWindow.winfo_id())
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            delta_w = (right - left) - self.rootWindow.winfo_width()
            delta_h = (bottom - top) - self.rootWindow.winfo_height()
            offset_x = self.rootWindow.winfo_rootx() - left
            offset_y = self.rootWindow.winfo_rooty() - top
            if delta_w or delta_h or offset_x or offset_y:
                self.rootWindow.geometry(
                    f"{rect.width - delta_w}x{rect.height - delta_h}"
                    f"+{rect.x + offset_x}+{rect.y + offset_y}"
                )
        except Exception:  # noqa: BLE001 - uncompensated is close
            pass

    def selectServer(self, value: StringVar | str):
        if isinstance(value, StringVar):
            new_server = value.get()
        else:
            new_server = value
        new_server = new_server.removeprefix("Server: ")
        if new_server == Config.getServer():
            return
        if not Status.is_paused():
            self.pause()
        Config.setServer(new_server)
        was_attack = Config.getAttack()
        Config.resetDefaults()
        if was_attack:
            disable_attack()
            FolderManager.delete_file(f"{Dir.SESSION}/battle.png")
        self.resetModuleCheckboxes()
        self.resetHuntAndContainer()
        setup()
        # setup() minimizes every window (Win+M) and then brings them back;
        # make sure the Tibia client and the bot itself are restored before
        # reload() re-locates the modules.
        WindowManager.activate("Tibia -")
        WindowManager.activate(uid)
        self.reload()
        Console.log(f"Server: {Config.getServer()}")

    def selectMonitor(self, value: StringVar | str):
        if isinstance(value, StringVar):
            label = value.get()
        else:
            label = value
        new_monitor = int(label.removeprefix("Monitor: "))
        if new_monitor == Config.getMonitor():
            return
        # reload() clears the session folder and re-locates every module;
        # pause first (like selectServer) so the main loop / stats worker
        # are not acting on half-reloaded state while it runs.
        if not Status.is_paused():
            self.pause()
        Config.setMonitor(new_monitor)
        self.reload()
        Console.log(f"Monitor: {Config.getMonitor()}")

    def _applyCaptureSelection(self):
        """Probe the selected source and re-locate components with it.

        Switching the dropdown alone used to change only future
        screenshots: already-located component boxes stayed as the
        old source found them, and a broken OBS setup silently fell
        back to screen capture, so both modes looked identical.
        Now: probe OBS immediately and log the result (index,
        backend, frame size — or the exact failure reason), and
        reload() like a monitor switch does so components are
        re-located through the new source. If the probe fails, skip
        the reload (modules keep their boxes) and say so loudly."""
        if Config.getCaptureSource() == "obs":
            ok, message = ImageLocator.probe_obs()
            Console.log(f"Capture: {message}")
            if not ok:
                Console.log(
                    "Capture: NOT reloading — fix the camera index / "
                    "OBS Virtual Camera and select the source again. "
                    "Until then actions stay paused (no SCREEN "
                    "fallback) and OBS is retried automatically."
                )
                return
        else:
            Console.log("Capture: Screen (screenshot)")
        self.reload()

    def selectCapture(self, value: StringVar | str):
        # ImageLocator reads the capture source on every screenshot,
        # so no restart is needed; _applyCaptureSelection probes the
        # new source and re-locates components through it. OBS
        # Virtual Camera is usually index 1 when a real webcam is
        # 0 — change the Camera field if it is not.
        if isinstance(value, StringVar):
            label = value.get()
        else:
            label = value
        label = label.removeprefix("Capture: ")
        new_source = Config.getCaptureSourceKey(label)
        if new_source == Config.getCaptureSource():
            # Re-selecting the current source re-probes/reloads, so
            # it doubles as a retry after fixing OBS or the index.
            if new_source == "obs":
                self._applyCaptureSelection()
            return
        Config.setCaptureSource(new_source)
        Console.log(f"Capture: {Config.getCaptureSourceLabel()}")
        self._applyCaptureSelection()

    def _onObsCameraIndex(self, event=None):
        # Apply the camera index when the user presses Enter or leaves
        # the field; revert to the current value on bad input.
        raw = self.obs_camera_var.get().strip()
        try:
            value = int(raw)
            if value < 0:
                raise ValueError
        except ValueError:
            self.obs_camera_var.set(str(Config.getObsCameraIndex()))
            Console.log(
                f"Camera index: invalid ({raw!r}), "
                f"kept {Config.getObsCameraIndex()}"
            )
            return
        if value == Config.getObsCameraIndex():
            return
        Config.setObsCameraIndex(value)
        Console.log(f"Camera index: {value}")
        if Config.getCaptureSource() == "obs":
            # New index = new device: probe it now and re-locate
            # components through it, same as a source switch.
            self._applyCaptureSelection()

    def resetModuleCheckboxes(self):
        for var in self.option_vars:
            var.set(False)
        for checkbox in (
            self.checkbox_walk,
            self.checkbox_loot,
            self.checkbox_drop,
            self.checkbox_heal,
            self.checkbox_attack,
            self.checkbox_strike,
            self.checkbox_eat,
            self.checkbox_ring,
            self.checkbox_utura,
            self.checkbox_haste,
        ):
            checkbox.state(["!selected"])  # type: ignore

    def resetHuntAndContainer(self):
        # Same defaults as startup: waypoints and container both
        # empty. Empty waypoints force Walk off, empty container
        # forces Drop off.
        self.selected_hunt.set("")
        setHunt("")
        if Config.getWalk():
            Config.setWalk(False)
            self.option_vars[1].set(False)
            self.checkbox_walk.state(["!selected"])  # type: ignore
            Console.log("Walk: disabled (no waypoints selected)")
        self.selected_container.set("")
        GameUI.setContainer("")
        if Config.getDrop():
            Config.setDrop(False)
            self.option_vars[3].set(False)
            self.checkbox_drop.state(["!selected"])  # type: ignore
            Console.log("Drop: disabled (no container selected)")

    def _tryEnable(self, checkbox, var, setter, locate, name):
        """Enable a module and run its setup; revert the checkbox on failure.

        The locate step logs the failure and returns False; the bot stays
        open and the module must not stay enabled with nothing located.
        """
        setter(True)
        if not locate():
            self._revertModule(checkbox, var, setter, name)
            return False
        return True

    def _revertModule(self, checkbox, var, setter, name):
        """Disable a module whose setup failed; the bot stays open."""
        setter(False)
        var.set(False)
        checkbox.state(["!selected"])  # type: ignore
        Console.log(f"{name}: setup failed, disabled")

    def toggleAttack(self):
        self.checkbox_attack.state(  # type: ignore
            ["!selected" if Config.getAttack() else "selected"],
        )
        if Config.getAttack():
            Config.setAttack(False)
            disable_attack()
            FolderManager.delete_file(f"{Dir.SESSION}/battle.png")
        else:
            Config.setAttack(True)
            enable_attack()
            if not setupAttack():
                Config.setAttack(False)
                disable_attack()
                self.option_vars[5].set(False)
                self.checkbox_attack.state(["!selected"])  # type: ignore
                Console.log("Attack: setup failed, disabled")
        Console.log(f"Attack: {Config.getAttack()}")

    def toggleHeal(self):
        self.checkbox_heal.state(  # type: ignore
            ["!selected" if Config.getHeal() else "selected"],
        )
        if Config.getHeal():
            Config.setHeal(False)
        else:
            self._tryEnable(
                self.checkbox_heal,
                self.option_vars[4],
                Config.setHeal,
                GameUI.locateHealthBar,
                "Heal",
            )
        Console.log(f"Heal: {Config.getHeal()}")

    def toggleWalk(self):
        if not Config.getWalk() and not self.selected_hunt.get().strip():
            # No waypoints selected: Walk has nowhere to go.
            self.option_vars[1].set(False)
            self.checkbox_walk.state(["!selected"])  # type: ignore
            Console.log("Walk: select waypoints first")
            return
        self.checkbox_walk.state(  # type: ignore
            ["!selected" if Config.getWalk() else "selected"],
        )
        if Config.getWalk():
            Config.setWalk(False)
        else:
            self._tryEnable(
                self.checkbox_walk,
                self.option_vars[1],
                Config.setWalk,
                GameUI.locateMap,
                "Walk",
            )
        Console.log(f"Walk: {Config.getWalk()}")

    def toggleLoot(self):
        self.checkbox_loot.state(  # type: ignore
            ["!selected" if Config.getLoot() else "selected"],
        )
        if Config.getLoot():
            Config.setLoot(False)
        else:
            self._tryEnable(
                self.checkbox_loot,
                self.option_vars[2],
                Config.setLoot,
                lambda: Config.getDrop() or GameUI.locateGameWindow(),
                "Loot",
            )
        Console.log(f"Loot: {Config.getLoot()}")

    def toggleEat(self):
        self.checkbox_eat.state(  # type: ignore
            ["!selected" if Config.getEat() else "selected"],
        )
        if Config.getEat():
            Config.setEat(False)
        else:
            self._tryEnable(
                self.checkbox_eat,
                self.option_vars[7],
                Config.setEat,
                lambda: GameUI.locateStatsWindow()
                and (Config.getDrop() or GameUI.locateDropContainer()),
                "Eat",
            )
        Console.log(f"Eat: {Config.getEat()}")

    def toggleDrop(self):
        if not Config.getDrop() and not self.selected_container.get().strip():
            # No container selected: Drop has nowhere to look.
            self.option_vars[3].set(False)
            self.checkbox_drop.state(["!selected"])  # type: ignore
            Console.log("Drop: select container first")
            return
        self.checkbox_drop.state(  # type: ignore
            ["!selected" if Config.getDrop() else "selected"],
        )
        if Config.getDrop():
            Config.setDrop(False)
        else:
            self._tryEnable(
                self.checkbox_drop,
                self.option_vars[3],
                Config.setDrop,
                lambda: (Config.getEat() or GameUI.locateDropContainer())
                and (Config.getLoot() or GameUI.locateGameWindow()),
                "Drop",
            )
        Console.log(f"Drop: {Config.getDrop()}")

    def toggleHaste(self):
        self.checkbox_haste.state(  # type: ignore
            ["!selected" if Config.getHaste() else "selected"],
        )
        if Config.getHaste():
            Config.setHaste(False)
        else:
            self._tryEnable(
                self.checkbox_haste,
                self.option_vars[10],
                Config.setHaste,
                GameUI.locateStatsWindow,
                "Haste",
            )
        Console.log(f"Haste: {Config.getHaste()}")

    def toggleRing(self):
        self.checkbox_ring.state(  # type: ignore
            ["!selected" if Config.getRing() else "selected"],
        )
        if Config.getRing():
            Config.setRing(False)
        else:
            self._tryEnable(
                self.checkbox_ring,
                self.option_vars[8],
                Config.setRing,
                GameUI.locateRingSlot,
                "Ring",
            )
        Console.log(f"Ring: {Config.getRing()}")

    def toggleUtura(self):
        self.checkbox_utura.state(  # type: ignore
            ["!selected" if Config.getUtura() else "selected"],
        )
        if Config.getUtura():
            Config.setUtura(False)
        else:
            self._tryEnable(
                self.checkbox_utura,
                self.option_vars[9],
                Config.setUtura,
                GameUI.locateStatsWindow,
                "Utura",
            )
        Console.log(f"Utura: {Config.getUtura()}")

    def toggleStrike(self):
        self.checkbox_strike.state(  # type: ignore
            ["!selected" if Config.getStrike() else "selected"],
        )
        if Config.getStrike():
            Config.setStrike(False)
        else:
            Config.setStrike(True)
        Console.log(f"Strike: {Config.getStrike()}")

    def selectHunt(self, value: StringVar | str) -> None:
        if isinstance(value, StringVar):
            value = value.get()
        hunt = value.removeprefix("Waypoints: ")
        setHunt(hunt)
        if not hunt.strip() and Config.getWalk():
            Config.setWalk(False)
            self.option_vars[1].set(False)
            self.checkbox_walk.state(["!selected"])  # type: ignore
            Console.log("Walk: disabled (no waypoints selected)")
        self.reload()
        Console.log(f"Selected hunt: {hunt if hunt.strip() else '(none)'}")

    def selectContainer(self, value: StringVar | str):
        if isinstance(value, StringVar):
            value = value.get()
        container = value.removeprefix("Container: ")
        GameUI.setContainer(container)
        if not container.strip() and Config.getDrop():
            Config.setDrop(False)
            self.option_vars[3].set(False)
            self.checkbox_drop.state(["!selected"])  # type: ignore
            Console.log("Drop: disabled (no container selected)")
        self.reload()
        Console.log(
            f"Selected container: {container if container.strip() else '(none)'}"
        )

    def configure_widgets(self):
        style = ttk.Style(self.rootWindow)
        # style.theme_use('clam')
        style.configure("Custom.TFrame", background="#f9f9f9")  # type: ignore
        style.configure("Custom.TLabel", background="#f9f9f9")  # type: ignore
        # Dropdowns are readonly Comboboxes (see _dropdown):
        # left-aligned text, no fixed char width -- width=10 on
        # the old OptionMenus truncated "Server: Tibia.com".
        style.configure(  # type: ignore
            "Pause.TButton",
            padding=5,
            width=10,
            borderRadius=11,
            background="#f9f9f9",
        )
        style.map(  # type: ignore
            "Pause.TButton",
            foreground=[("disabled", "red")],
        )
        style.configure(  # type: ignore
            "Resume.TButton",
            padding=5,
            width=10,
            borderRadius=11,
            background="#f9f9f9",
        )
        style.map(  # type: ignore
            "Resume.TButton",
            foreground=[("disabled", "green")],
        )
        style.configure(  # type: ignore
            "Reload.TButton",
            padding=5,
            width=10,
            borderRadius=11,
            background="#f9f9f9",
        )
        style.configure(  # type: ignore
            "Custom.TCheckbutton",
            background="#f9f9f9",
            foreground="red",
        )
        style.map(  # type: ignore
            "Custom.TCheckbutton",
            foreground=[("selected", "green")],
        )

        self.rootWindow.title(uid)
        # Default until apply_window_layout() fits the window into
        # the free strip beside Tibia at startup (~345px wide on a
        # 1366x768 monitor). Resizable; manual adjustments stick,
        # reload never re-applies the split.
        self.rootWindow.geometry("382x428")
        self.rootWindow.minsize(300, 428)
        self.rootWindow.configure(bg="#f9f9f9")
        self.rootWindow.resizable(True, True)
        self.frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        def grid_row(frame, widgets, weights=None, sticky="ew"):
            """Lay widgets in one grid row stretching with the
            window. Equal weights = equal columns; weight 0 keeps
            the widget's natural size. Uniform 6px gaps, no
            separator widgets, outer padding comes from the root
            frame's padx=8."""
            frame.pack(fill=tk.X)
            weights = weights or [1] * len(widgets)
            for col, (widget, weight) in enumerate(zip(widgets, weights)):
                frame.columnconfigure(col, weight=weight)
                widget.grid(
                    row=0,
                    column=col,
                    sticky=sticky,
                    padx=(0, 6) if col < len(widgets) - 1 else 0,
                    pady=2,
                )

        # buttons: three equal columns
        grid_row(
            self.buttons_frame,
            [self.button_resume, self.button_pause, self.button_reload],
        )

        def pair_row(frame, left, right):
            """Two label+control pairs in one row: left pair takes
            3/5 of the width, right pair 2/5. Uniform columns
            with weights 3/2 keep that ratio exact (plain weights
            let requested sizes skew it). The gap between pairs
            lives inside the right pair (label left padding) so
            group widths stay exact fifths. Labels are
            fixed-width, so controls line up across paired rows."""
            frame.pack(fill=tk.X)
            frame.columnconfigure(0, weight=3, uniform="pair-fifths")
            frame.columnconfigure(1, weight=2, uniform="pair-fifths")
            for group, column, label_padx in (
                (left, 0, (0, 6)),
                (right, 1, (8, 6)),
            ):
                group_frame, label, control = group
                group_frame.grid(
                    row=0, column=column, sticky="ew", pady=2
                )
                group_frame.columnconfigure(0, weight=0)
                group_frame.columnconfigure(1, weight=1)
                label.grid(row=0, column=0, sticky="w", padx=label_padx)
                control.grid(row=0, column=1, sticky="ew")

        # server (3/5) / monitor (2/5)
        self.checkbox_separator1.pack()
        pair_row(
            self.checkbox_frame1,
            (self.server_group, self.label_server, self.dropdown_server),
            (self.monitor_group, self.label_monitor, self.dropdown_monitor),
        )

        # capture source (3/5) / camera index (2/5)
        self.capture_separator.pack()
        pair_row(
            self.capture_frame,
            (self.capture_group, self.label_capture, self.dropdown_capture),
            (self.camera_group, self.obs_camera_label, self.entry_obs_camera),
        )

        # All module/stats checkboxes share one uniform 3-column
        # grid (same column x in every row frame, left-aligned),
        # so columns line up vertically instead of the old
        # 3-col rows over an offset 2x2 stats block.
        def checkbox_row(frame, boxes):
            frame.pack(fill=tk.X)
            for col in range(3):
                frame.columnconfigure(col, weight=1, uniform="checks")
            for col, box in enumerate(boxes):
                box.grid(row=0, column=col, sticky="w", pady=1)

        self.checkbox_separator2.pack()
        checkbox_row(
            self.checkbox_frame2,
            [self.checkbox_walk, self.checkbox_loot, self.checkbox_drop],
        )
        self.checkbox_separator3.pack()
        checkbox_row(
            self.checkbox_frame3,
            [
                self.checkbox_heal,
                self.checkbox_attack,
                self.checkbox_strike,
            ],
        )
        self.checkbox_separator4.pack()
        checkbox_row(
            self.checkbox_frame4,
            [self.checkbox_eat, self.checkbox_ring, self.checkbox_utura],
        )
        self.checkbox_separator5.pack()
        checkbox_row(self.checkbox_frame5, [self.checkbox_haste])

        # container / waypoints: stacked full-width label+dropdown
        # rows so long values ("FL Poison Spider") never clip
        self.dropdown_separator1.pack()
        self.dropdown_frame.pack(fill=tk.X)
        self.dropdown_frame.columnconfigure(0, weight=0)
        self.dropdown_frame.columnconfigure(1, weight=1)
        self.label_container.grid(
            row=0, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.dropdown_container.grid(row=0, column=1, sticky="ew", pady=2)
        self.label_hunt.grid(
            row=1, column=0, sticky="w", padx=(0, 6), pady=2
        )
        self.dropdown_hunt.grid(row=1, column=1, sticky="ew", pady=2)

        # console fills all remaining height (log cap + thread-safe
        # queue live in Console itself)
        self.console_separator.pack()
        grid_row(
            self.console_buttons_frame,
            [self.button_copy_logs, self.button_session_folder],
        )
        self.console.pack(fill=tk.BOTH, expand=True)

        HWND = windll.user32.GetParent(self.rootWindow.winfo_id())
        windll.dwmapi.DwmSetWindowAttribute(
            HWND, 35, byref(c_int(0x00140E0C)), sizeof(c_int)
        )
        windll.dwmapi.DwmSetWindowAttribute(
            HWND, 36, byref(c_int(0x00FFFFFF)), sizeof(c_int)
        )
        windll.dwmapi.DwmSetWindowAttribute(
            HWND, 34, byref(c_int(0x00312C8D)), sizeof(c_int)
        )

    def _toggle_pause_hotkey(self):
        # Global Pause key, pressed while Tibia may be focused:
        # same state as the Pause/Resume buttons, but never steal
        # focus from the game.
        target = "RUNNING" if Status.is_paused() else "PAUSED"
        Console.log(f"Pause key: {target}")
        if Status.is_paused():
            self.resume(focus=False)
        else:
            self.pause(focus=False)

    def _pause_hotkey_poll(self):
        # Listener thread only queues; toggling (Tk widgets) runs
        # here on the GUI thread.
        try:
            if getattr(self, "_pause_hotkey", None) is not None:
                self._pause_hotkey.poll()
        except Exception:  # noqa: BLE001 - hotkey never breaks GUI
            pass
        self.rootWindow.after(50, self._pause_hotkey_poll)

    def _auto_pause(self):
        # Resource spike: pause briefly, then auto-resume after
        # 1s so the character is not left undefended. The spike
        # detector stays disarmed (cooldown), so resuming cannot
        # immediately re-trigger. A manual Pause/Resume in that
        # second cancels the pending auto-resume via the token.
        if Status.is_paused():
            return
        self.pause(focus=False)
        token = getattr(self, "_auto_resume_token", 0) + 1
        self._auto_resume_token = token
        Console.log("Resources: auto-resuming in 1s")
        self.rootWindow.after(1000, self._auto_resume, token)

    def _auto_resume(self, token):
        if token != getattr(self, "_auto_resume_token", None):
            return
        if Status.is_paused():
            Console.log("Resources: auto-resumed after spike")
            self.resume(focus=False)

    def _resources_tick(self):
        # GUI timer, independent of RUNNING/PAUSED: the monitor
        # used to be called only from the main-loop tick, so a
        # paused/short run (or a silent counter failure) produced
        # zero lines. First line ~2s after startup, then 30s.
        try:
            resources.maybe_log()
        except Exception:  # noqa: BLE001 - monitor never breaks GUI
            pass
        self.rootWindow.after(5000, self._resources_tick)

    def start(self):
        crash_path = crash.install()
        self.configure_widgets()
        self._layout_ready = True
        self.rootWindow.update_idletasks()
        self.apply_window_layout()
        Console.log(f"Session log: {log.session_path()}", level="Config")
        if crash_path:
            Console.log(f"Crash log: {crash_path}", level="Config")
        self._pause_hotkey = PauseHotkey(self._toggle_pause_hotkey)
        self._pause_hotkey.start()
        self.rootWindow.after(50, self._pause_hotkey_poll)
        resources.set_auto_pause_callback(self._auto_pause)
        resources.set_is_paused_provider(Status.is_paused)
        self.rootWindow.after(2000, self._resources_tick)
        self._restore_watchdog_state()
        self.rootWindow.after(2000, self._watchdog_tick)
        self.rootWindow.mainloop()


if __name__ == "__main__":
    gui_manager = GUIManager()
    gui_manager.start()
