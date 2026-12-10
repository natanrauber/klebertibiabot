import datetime as dt
import threading
import tkinter as tk
from ctypes import byref, c_int, sizeof, windll
from tkinter import StringVar, ttk

from lib.config import (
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
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.folder_manager import FolderManager
from lib.utils.interface import GameUI
from lib.utils.status import Status
from lib.utils.window_manager import WindowManager


class GUIManager:

    def __init__(self):
        # root
        self.rootWindow = tk.Tk()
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
        self.selected_server = tk.StringVar(self.checkbox_frame1)
        self.selected_server.set(f"Server: {Config.getServer()}")
        self.dropdown_server = ttk.OptionMenu(
            self.checkbox_frame1,
            self.selected_server,
            f"Server: {Config.getServer()}",
            *Config.getServerList(),
            command=self.selectServer,
        )
        self.server_monitor_separator = ttk.Frame(
            self.checkbox_frame1, height=10, width=8, style="Custom.TFrame"
        )
        self.selected_monitor = tk.StringVar(self.checkbox_frame1)
        self.selected_monitor.set(f"Monitor: {Config.getMonitor()}")
        self.dropdown_monitor = ttk.OptionMenu(
            self.checkbox_frame1,
            self.selected_monitor,
            f"Monitor: {Config.getMonitor()}",
            *Config.getMonitorList(),
            command=self.selectMonitor,
        )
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
        self.checkbox_haste = ttk.Checkbutton(
            self.checkbox_frame4,
            text=f"Haste [{HASTE_KEY.name.upper()}]",  # type: ignore
            variable=self.option_vars[10],
            style="Custom.TCheckbutton",
            command=self.toggleHaste,
        )
        self.overlay = None
        self._locate_attempts = 0

        # dropdowns
        self.selected_hunt = tk.StringVar(self.frame)
        self.selected_hunt.set(f"Waypoints: {getHuntList()[1]}")
        self.selectHunt(value=f"Waypoints: {getHuntList()[1]}")
        self.dropdown_separator1 = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.dropdown_frame = ttk.Frame(self.frame, style="Custom.TFrame")
        self.dropdown_hunt = ttk.OptionMenu(
            self.dropdown_frame,
            self.selected_hunt,
            f"Waypoints: {getHuntList()[1]}",
            *[f"Waypoints: {h}" for h in getHuntList()],
            command=self.selectHunt,
        )
        self.selected_container = tk.StringVar(self.frame)
        self.selected_container.set(
            f"Container: {GameUI.getContainerList()[1]}"
        )
        GameUI.setContainer(GameUI.getContainerList()[1])
        self.dropdown_separator2 = ttk.Frame(
            self.dropdown_frame, height=10, width=8, style="Custom.TFrame"
        )
        self.dropdown_container = ttk.OptionMenu(
            self.dropdown_frame,
            self.selected_container,
            f"Container: {GameUI.getContainerList()[1]}",
            *[f"Container: {c}" for c in GameUI.getContainerList()],
            command=self.selectContainer,
        )

        # console
        self.console_separator = ttk.Frame(
            self.frame, height=10, width=10, style="Custom.TFrame"
        )
        self.console = Console(self.frame)

        # Schedule the close method to be called at the next 6 AM
        now = dt.datetime.now()
        next_6am = now.replace(hour=6, minute=0, second=0, microsecond=0)
        if now >= next_6am:
            next_6am += dt.timedelta(days=1)
        time_to_wait = (next_6am - now).total_seconds() * 1000
        self.rootWindow.after(int(time_to_wait), self.close)

    def close(self):
        self.pause()
        self._destroy_overlay()
        self.rootWindow.destroy()
        self.rootWindow.quit()

    def _create_overlay(self):
        """Create the CV overlay window (main thread only). The overlay
        is always on: it is created once at GUI startup, with no checkbox
        or toggle. Returns False when the overlay is unavailable (e.g.
        SetWindowDisplayAffinity failed), in which case it stays off so
        the bot's screenshots stay clean."""
        from lib.utils.overlay import Overlay

        try:
            self.overlay = Overlay(self.rootWindow)
        except Exception:  # noqa: BLE001 - overlay must never break the GUI
            self.overlay = None
            return False
        if not self.overlay.available:
            self.overlay = None
            return False
        return True

    def _destroy_overlay(self):
        if getattr(self, "overlay", None) is not None:
            try:
                self.overlay.destroy()
            except Exception:  # noqa: BLE001 - overlay is being torn down
                pass
            self.overlay = None

    def resume(self):
        self.rootWindow.focus()
        Status.resume()
        self.rootWindow.focus()
        self.button_pause.config(state=tk.NORMAL, text="Pause")
        self.button_resume.config(state=tk.DISABLED, text="Running")
        self.button_reload.config(state=tk.DISABLED)
        loop_thread = threading.Thread(
            target=main_loop
        )  # create a "loop_thread" thread to run "main_loop"
        loop_thread.start()  # start the "loop_thread"

    def pause(self):
        self.rootWindow.focus()
        Status.pause()  # stops the "main_loop"
        self.button_resume.config(state=tk.NORMAL, text="Resume")
        self.button_pause.config(state=tk.DISABLED, text="Paused")
        self.button_reload.config(state=tk.NORMAL)

    def reload(self):
        self.rootWindow.focus()
        Console.log("Reloading...")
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

        # Refresh the overlay's regions too: the locates above only
        # cover enabled modules, but the overlay draws all six
        # regions — re-locate them all so its boxes match the game
        # after a reload (e.g. windows moved). Resets the retry
        # budget so the 30 s retry cycle can run again.
        if getattr(self, "overlay", None) is not None:
            self._locate_attempts = 0
            self._locate_regions_for_overlay()

        Console.log("Reload complete")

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
        Config.setMonitor(new_monitor)
        self.reload()
        Console.log(f"Monitor: {Config.getMonitor()}")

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
        default_hunt = getHuntList()[1]
        self.selected_hunt.set(f"Waypoints: {default_hunt}")
        setHunt(default_hunt)
        default_container = GameUI.getContainerList()[1]
        self.selected_container.set(f"Container: {default_container}")
        GameUI.setContainer(default_container)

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
        self.reload()
        Console.log(f"Selected hunt: {hunt}")

    def selectContainer(self, value: StringVar | str):
        if isinstance(value, StringVar):
            value = value.get()
        container = value.removeprefix("Container: ")
        GameUI.setContainer(container)
        self.reload()
        Console.log(f"Selected container: {container}")

    def configure_widgets(self):
        style = ttk.Style(self.rootWindow)
        # style.theme_use('clam')
        style.configure("Custom.TFrame", background="#f9f9f9")  # type: ignore
        style.configure(  # type: ignore
            "Pause.TButton",
            padding=5,
            width=16,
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
            width=16,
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
            width=16,
            borderRadius=11,
            background="#f9f9f9",
        )
        style.configure(  # type: ignore
            "Custom.TCheckbutton",
            background="#f9f9f9",
            foreground="red",
            width=10,
        )
        style.map(  # type: ignore
            "Custom.TCheckbutton",
            foreground=[("selected", "green")],
        )

        self.rootWindow.title(uid)
        self.rootWindow.geometry("382x388")
        self.rootWindow.configure(bg="#f9f9f9")
        self.rootWindow.resizable(False, False)
        self.frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # buttons
        self.buttons_frame.pack()
        self.button_resume.pack(side=tk.LEFT)
        self.button_separator1.pack(side=tk.LEFT)
        self.button_pause.pack(side=tk.LEFT)
        self.button_separator2.pack(side=tk.LEFT)
        self.button_reload.pack(side=tk.LEFT)

        # checkboxes
        self.checkbox_separator1.pack()
        self.checkbox_frame1.pack(fill=tk.BOTH, expand=True)
        self.dropdown_server.configure(width=24)
        self.dropdown_server.pack(side=tk.LEFT)
        self.server_monitor_separator.pack(side=tk.LEFT)
        self.dropdown_monitor.configure(width=24)
        self.dropdown_monitor.pack(side=tk.LEFT)
        self.checkbox_separator2.pack()
        self.checkbox_frame2.pack(fill=tk.BOTH, expand=True)
        self.checkbox_walk.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_loot.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_drop.pack(side=tk.LEFT, padx=(0, 0))
        self.checkbox_separator3.pack()
        self.checkbox_frame3.pack(fill=tk.BOTH, expand=True)
        self.checkbox_heal.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_attack.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_strike.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_separator4.pack()
        self.checkbox_frame4.pack(fill=tk.BOTH, expand=True)
        self.checkbox_eat.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_ring.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_utura.pack(side=tk.LEFT, padx=(0, 10))
        self.checkbox_haste.pack(side=tk.LEFT, padx=(0, 0))

        # dropdowns
        self.dropdown_separator1.pack()
        self.dropdown_frame.pack()
        self.dropdown_container.configure(width=24)
        self.dropdown_container.pack(side=tk.LEFT)
        self.dropdown_separator2.pack(side=tk.LEFT)
        self.dropdown_hunt.configure(width=24)
        self.dropdown_hunt.pack(side=tk.LEFT)

        # console
        self.console_separator.pack()
        self.console.pack(fill=tk.BOTH)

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

    def _locate_regions_for_overlay(self):
        """Locate the GameUI regions once for the overlay (see
        overlay.locate_regions_for_overlay). Retried every 30 s while
        regions are still missing, up to 10 attempts, so opening the
        Tibia client after the bot still gets boxes without a restart
        or enabling a module."""
        from lib.utils.overlay import locate_regions_for_overlay

        if getattr(self, "overlay", None) is None:
            return
        located = locate_regions_for_overlay()
        Console.log(f"Overlay: located {located}/6 regions")
        self._locate_attempts += 1
        if located < 6 and self._locate_attempts < 10:
            self.rootWindow.after(30000, self._locate_regions_for_overlay)

    def start(self):
        self.configure_widgets()
        # The overlay is always on (no checkbox): create it once at
        # startup on the tkinter main thread. If capture exclusion is
        # unavailable it stays off and the bot runs normally.
        if self._create_overlay():
            Console.log("Overlay: on")
            # Regions are otherwise only located when their module is
            # switched on — locate them once shortly after the window
            # shows so the overlay has boxes to draw right away.
            self.rootWindow.after(500, self._locate_regions_for_overlay)
        else:
            Console.log("Overlay: unavailable, disabled")
        self.rootWindow.mainloop()


if __name__ == "__main__":
    gui_manager = GUIManager()
    gui_manager.start()
