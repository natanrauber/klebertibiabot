import threading
import time
from typing import Any, Optional

from pyscreeze import Box

from lib.config import MAX_CLEANER_AMOUNT, Config
from lib.utils.console import Console
from lib.utils.dir import Dir
from lib.utils.image_locator import ImageLocator
from lib.utils.interface import GameUI
from lib.utils.mouse import Mouse
from lib.utils.session import session_paused
from lib.utils.status import Status

# Detection latency vs CPU balance. The old loop rescanned
# continuously with no sleep: two threads template-matching half
# the blacklist each, recapturing the container region for every
# template, saturated a core (CPU 121% sustained -> resource
# auto-pause, 2026-12-13) -- and paradoxically made detection
# slow, because every pass queued behind that saturation.
# Now: poll the container region cheaply every 250ms (one region
# capture + a downsampled signature, no template matching); run
# the full blacklist scan only when the signature changed, i.e.
# something was looted/moved. Clean container = near-zero cost;
# new item = detected within ~one poll + one scan pass. A forced
# full scan every CLEANER_SCAN_INTERVAL_SECONDS is the safety net
# in case a change slips past the signature. After a drop the
# cleaner waits CLEANER_DROP_SETTLE_SECONDS before rescanning
# (contents shifted, more may follow).
CLEANER_POLL_INTERVAL_SECONDS = 0.25
CLEANER_SCAN_INTERVAL_SECONDS = 3.0
# Settle time after each successful drop, before the next
# scan/drop attempt: detection is fast enough that without this
# the cleaner repeated the drop action faster than the game
# could process it (Natan, 2026-12-13). Detection itself
# (poll/signature) is unchanged -- only the post-drop wait.
CLEANER_DROP_SETTLE_SECONDS = 1.0

_active_cleaners: list[int] = []
_last_checked: list[int] = []
# Guards _active_cleaners/_last_checked. Registration used to happen
# inside the cleaner thread, so consecutive main-loop ticks saw
# cleanerAmount() == 0 and spawned duplicates that all claimed the
# same id; the second addCleaner() then crashed the thread with
# ValueError('list.remove(x): x not in list'). Claims now happen
# atomically, on the spawning thread, before the thread starts.
_registry_lock = threading.Lock()
_drop_lock = threading.Lock()


def _getBlackList() -> list[str]:
    return Dir.getFiles(Dir.BLACKLIST)


def cleanerAmount():
    with _registry_lock:
        return len(_active_cleaners)


def _drop(box: Box) -> None:
    # Bounded wait for the mouse instead of unbounded recursion.
    deadline = time.monotonic() + 5.0
    while Mouse.is_locked():
        if time.monotonic() >= deadline:
            return
        time.sleep(0.1)
    Mouse.lock(True)
    try:
        _initPos: tuple[Any, Any] = Mouse.get_pos()
        Mouse.press_left((box.left + 16, box.top + 16))
        Mouse.release_left((Config.getScreenCenterX(), Config.getScreenCenterY()))
        Mouse.set_pos(_initPos, useOffSet=False)
    finally:
        Mouse.lock(False)


def _getItemName(image: str) -> str:
    aux: list[str] = image.split(".")[0].split("/")
    name: str = aux[len(aux) - 1]
    return name


def _ensure_ids_locked() -> None:
    if not _last_checked and not _active_cleaners:
        _last_checked.extend(range(MAX_CLEANER_AMOUNT))


def getCleanerId() -> Optional[int]:
    """Next unclaimed cleaner id, or None when all slots are taken.
    Peek only -- use claimCleanerId() to actually take the slot."""
    with _registry_lock:
        _ensure_ids_locked()
        return _last_checked[0] if _last_checked else None


def claimCleanerId() -> Optional[int]:
    """Atomically take a cleaner slot. Returns the id, or None if
    MAX_CLEANER_AMOUNT cleaners are already registered (duplicate
    spawn -- the caller must not start another scan thread)."""
    with _registry_lock:
        _ensure_ids_locked()
        if not _last_checked or len(_active_cleaners) >= MAX_CLEANER_AMOUNT:
            return None
        _id = _last_checked.pop(0)
        _active_cleaners.append(_id)
        return _id


def getList(id: int):
    _blackList = _getBlackList()
    _len = len(_blackList)
    _eachLen = int(_len / MAX_CLEANER_AMOUNT)
    _start = (_eachLen * (id + 1)) - _eachLen
    _end = _eachLen * (id + 1)
    if (_end - 1 + _eachLen) > _len:
        _end = _len
    return _blackList[_start:_end]


def activeCleaners() -> list[int]:
    with _registry_lock:
        return list(_active_cleaners)


def addCleaner(id: int):
    """Idempotent: registering the same id twice is a no-op, never
    a ValueError from list.remove()."""
    with _registry_lock:
        _ensure_ids_locked()
        if id in _last_checked:
            _last_checked.remove(id)
        if id not in _active_cleaners:
            _active_cleaners.append(id)


def removeCleaner(id: int):
    """Idempotent: removing an unregistered id is a no-op."""
    with _registry_lock:
        if id in _active_cleaners:
            _active_cleaners.remove(id)
        if id not in _last_checked:
            _last_checked.append(id)


def _region_signature(region_image) -> Optional[bytes]:
    """Cheap change signature of a captured container region:
    every 4th pixel, raw bytes. Comparing signatures is orders of
    magnitude cheaper than template-matching the blacklist, and a
    looted/moved item always changes some sampled pixels. None
    (unhashable capture) means 'always scan'."""
    try:
        return region_image[::4, ::4].tobytes()
    except Exception:
        return None


def _ordered(_list: list[str], recent: list[str]) -> list[str]:
    """Recently-dropped items first: loot comes in streaks of the
    same creature, so the next hit is usually the same template.
    Early exit on first hit makes ordering directly cut latency."""
    if not recent:
        return _list
    return [i for i in recent if i in _list] + [i for i in _list if i not in recent]


def _scan_once(
    _list: list[str],
    signatures: dict,
    recent: list[str],
    force: bool = False,
) -> bool:
    """One poll over the container windows. Returns True if an
    item was dropped. Per window: capture the region once; if its
    signature is unchanged since the last full scan (and not
    forced), skip template matching entirely -- clean container,
    near-zero cost. Changed region: match this cleaner's slice of
    the blacklist against the shared capture, early-exit on the
    first hit, drop it, and let the caller rescan immediately."""
    for _window in GameUI.getContainerWindows():
        if Status.is_paused():
            return False
        _region_image = ImageLocator.screenshot_region_rgb(_window)
        if _region_image is None and Config.getCaptureSource() == "obs":
            continue  # no frame; retry next poll, don't recapture per template
        _key = (int(_window.left), int(_window.top))
        _signature = _region_signature(_region_image)
        if (
            not force
            and _signature is not None
            and signatures.get(_key) == _signature
        ):
            continue  # container unchanged since last full scan
        for _image in _ordered(_list, recent):
            if Status.is_paused():
                return False
            _box = ImageLocator.get_pos_on_region(
                _image, _window, grayscale=True, screenshot=_region_image
            )
            if isinstance(_box, Box) and _drop_lock.acquire(blocking=False):
                try:
                    if Config.getDrop():
                        Console.log(f"Dropping {_getItemName(_image)}", level="Action")
                        _drop(_box)
                        if _image in recent:
                            recent.remove(_image)
                        recent.insert(0, _image)
                        del recent[5:]
                        # Let the game process the drop before any
                        # next scan/drop; interruptible by pause.
                        _sleep_interruptible(CLEANER_DROP_SETTLE_SECONDS)
                        # Contents shifted: forget the signature so
                        # the immediate rescan really rescans.
                        signatures.pop(_key, None)
                        return True
                finally:
                    _drop_lock.release()
        if _signature is not None:
            signatures[_key] = _signature
    return False


def _sleep_interruptible(seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while not Status.is_paused():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.2, remaining))


def dropBlackList(_id: Optional[int] = None):
    if _id is None:
        _id = claimCleanerId()
        if _id is None:
            return
    _list = getList(_id)
    _error_logged = False
    _signatures: dict = {}
    _recent: list[str] = []
    _last_forced = 0.0
    try:
        while not Status.is_paused() and (Config.getEat() or Config.getDrop()):
            # Logged out: container windows are gone; do not
            # scan/drop against the login screen.
            if session_paused():
                _sleep_interruptible(0.5)
                continue
            _force = (
                time.monotonic() - _last_forced >= CLEANER_SCAN_INTERVAL_SECONDS
            )
            try:
                dropped = _scan_once(_list, _signatures, _recent, force=_force)
            except Exception as e:  # noqa: BLE001 - cleaner must never die silently
                if not _error_logged:
                    Console.log(f"Cleaner {_id} scan error (continuing): {e!r}", level="Error")
                    _error_logged = True
                dropped = False
            if _force:
                _last_forced = time.monotonic()
            if dropped:
                continue  # immediate rescan: more items may follow
            _sleep_interruptible(CLEANER_POLL_INTERVAL_SECONDS)
    finally:
        Console.log(f"Removing cleaner {_id}")
        removeCleaner(_id)


class Cleaner(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
        # Claim the slot synchronously on the spawning thread so
        # cleanerAmount() is correct on the very next main-loop
        # tick and duplicate spawns get None instead of the same id.
        self._cleaner_id = claimCleanerId()

    def run(self):
        if self._cleaner_id is None:
            return  # duplicate spawn; slots already full
        dropBlackList(self._cleaner_id)
