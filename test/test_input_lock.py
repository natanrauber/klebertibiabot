import threading

from lib.utils.input_lock import input_allowed, input_lock
from lib.utils.status import Status


def test_input_lock_is_reentrant():
    # A thread holding a sequence (Mouse.lock(True)) must still
    # be able to press/click inside it.
    with input_lock:
        with input_lock:
            pass


def test_input_lock_blocks_other_threads():
    acquired = []

    def contender():
        with input_lock:
            acquired.append(True)

    with input_lock:
        worker = threading.Thread(target=contender)
        worker.start()
        worker.join(timeout=0.2)
        assert acquired == []
    worker.join(timeout=1)
    assert acquired == [True]


def test_input_not_allowed_while_paused():
    Status._is_paused = True
    assert input_allowed() is False
