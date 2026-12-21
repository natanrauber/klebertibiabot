"""GUI runtime: start/stop/pause/reload, timers and log actions.

Phase 5 (architecture plan): extracted from gui_manager.py, which
keeps only widgets/layout/selects/toggles. GuiRuntime is a mixin --
GUIManager inherits it, methods keep using self.* (rootWindow,
buttons, checkboxes) exactly as before, no call site changes.
"""

import threading
import tkinter as tk

from lib.config import Config
from lib.main_loop import main_loop
from lib.modules.attack import disable_attack, setupAttack
from lib.utils import crash, resources
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.folder_manager import FolderManager
from lib.utils.interface import GameUI
from lib.utils.pause_hotkey import PauseHotkey
from lib.utils.session import reset_session_state
from lib.utils.status import Status


class GuiRuntime:
    def copy_logs(self):
        text = self.console.get_text()
        self.rootWindow.clipboard_clear()
        self.rootWindow.clipboard_append(text)
        self.rootWindow.update()  # keep clipboard after focus change
        Console.log(f"Logs copied to clipboard ({len(text)} chars)")

    def open_session_folder(self):
        import os

        os.makedirs(Dir.SESSION, exist_ok=True)
        FolderManager.open_folder(Dir.SESSION)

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
        if crash_path:
            Console.log(f"Crash log: {crash_path}")
        self._pause_hotkey = PauseHotkey(self._toggle_pause_hotkey)
        self._pause_hotkey.start()
        self.rootWindow.after(50, self._pause_hotkey_poll)
        resources.set_auto_pause_callback(self._auto_pause)
        resources.set_is_paused_provider(Status.is_paused)
        self.rootWindow.after(2000, self._resources_tick)
        self.rootWindow.mainloop()
