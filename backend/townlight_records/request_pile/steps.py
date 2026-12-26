"""Long calculations about the request pile, in a thread that can rest, go on and stop.

The loops of the reading and the comparing call `step()`. Outside of such a thread it does nothing.
Each calculation has a thread of its own, so nothing else, such as the reading of a file, waits for
a free one. The thread is a daemon: a calculation that rests does not keep the program open.
"""
from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable

_LOOK_AGAIN = 0.02
_here = threading.local()


class Stopped(Exception):
    """Nobody wants the result any more."""


def step(count: int = 1) -> None:
    """One small part of a calculation is next. Waits here while the calculation rests."""
    work = getattr(_here, "work", None)
    if work is not None:
        work.look(count)


class Work:
    """One calculation. It works until it is done, or until nobody asked for it for `lease` seconds."""

    def __init__(self, function: Callable, *args, lease: float | None = None):
        self.steps = 0
        self._call = lambda: function(*args)
        self._lease = lease
        self._until = None if lease is None else time.monotonic() + lease
        # Each look and each change of the flags goes through it, so no change can get lost.
        self._flags = threading.Condition()
        self._resting = False
        self._stopped = False
        self._result = None
        self._error: BaseException | None = None
        self._thread = threading.Thread(target=self._run, name="request-pile-work", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        _here.work = self
        try:
            self._result = self._call()
        except BaseException as error:  # noqa: BLE001 - `wait` raises it where somebody waits
            self._error = error

    def look(self, count: int) -> None:
        with self._flags:
            if self._until is not None and time.monotonic() > self._until:
                self._resting = True
            while self._resting and not self._stopped:
                self._flags.wait()
            if self._stopped:
                raise Stopped
        self.steps += count

    def rest(self) -> None:
        with self._flags:
            self._resting = True

    def go_on(self) -> None:
        with self._flags:
            if self._lease is not None:
                self._until = time.monotonic() + self._lease
            self._resting = False
            self._flags.notify_all()

    def stop(self) -> None:
        with self._flags:
            self._stopped = True
            self._flags.notify_all()

    async def done(self, seconds: float | None = None) -> bool:
        """Wait for the end, at most so long. A cancel lets the calculation rest at once."""
        self.go_on()
        end = None if seconds is None else time.monotonic() + seconds
        try:
            while self._thread.is_alive() and (end is None or time.monotonic() < end):
                await asyncio.sleep(_LOOK_AGAIN)
        except BaseException:
            self.rest()
            raise
        return not self._thread.is_alive()

    def result(self):
        if self._error is not None:
            raise self._error
        return self._result


async def run(function: Callable, *args):
    """The result of one calculation. After a cancel its thread stops at the next step."""
    work = Work(function, *args)
    try:
        await work.done()
        return work.result()
    finally:
        work.stop()
