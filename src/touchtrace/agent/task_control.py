"""Cooperative controls: stop only at a boundary before issuing another call."""

import asyncio
from collections.abc import Callable


class StopRequested(Exception):
    """The operator requested no further model or device calls."""


class TaskControl:
    def __init__(self, changed: Callable[[str], None] = lambda state: None):
        self.changed = changed
        self._resume = asyncio.Event()
        self._resume.set()
        self.stopped = False

    def pause(self) -> None:
        self._resume.clear()

    def resume(self) -> None:
        self._resume.set()

    def stop(self) -> None:
        self.stopped = True
        self._resume.set()

    async def checkpoint(self) -> None:
        if self.stopped:
            raise StopRequested()
        if not self._resume.is_set():
            self.changed("paused")
            await self._resume.wait()
            if self.stopped:
                raise StopRequested()
            self.changed("running")
