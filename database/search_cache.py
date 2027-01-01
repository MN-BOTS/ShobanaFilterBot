"""Short-lived catalog pages and shared reads for concurrent identical searches."""

import asyncio
from collections import OrderedDict
import time


def _result_is_empty(result):
    return not result


class SearchCache:
    """Page cache with an optional longer lifetime for pages that found nothing.

    A rare title costs the full database scan every time it is typed. Such a
    search usually returns an empty page ("No matching files found"), and an
    empty page is also the safest thing to keep: indexing drops those entries
    immediately (see :meth:`drop_empty`), so a freshly added file appears at
    once while repeats of an unknown title stay instant.

    ``empty_ttl`` and ``is_empty`` are opt-in; without them every entry uses
    ``ttl`` exactly as before.
    """

    def __init__(self, ttl=30, capacity=256, max_pending=64, empty_ttl=None, is_empty=None,
                 clock=time.monotonic):
        self._ttl = ttl
        self._now = clock
        self._empty_ttl = empty_ttl if empty_ttl and empty_ttl > ttl else None
        self._is_empty = is_empty or _result_is_empty
        self._capacity = capacity
        self._max_pending = max_pending
        self._values = OrderedDict()
        self._pending = {}
        self._generation = 0
        # Counts inserts so an empty page that was already being read when a
        # file landed is not pinned for the long empty lifetime.
        self._empties_epoch = 0

    def invalidate(self):
        # Searches that started before a catalog change must not refill the cache
        # or be joined by new requests after the change.
        self._generation += 1
        self._values.clear()

    def drop_empty(self):
        """Forget cached empty pages only; a newly indexed file may answer them.

        Unlike :meth:`invalidate` this keeps every page that has results, so a
        continuously indexing catalog no longer throws away popular searches.
        """
        self._empties_epoch += 1
        empty_keys = [key for key, (_, _, result) in self._values.items() if self._is_empty(result)]
        for key in empty_keys:
            self._values.pop(key, None)

    async def get_or_load(self, key, load):
        cached = self._values.get(key)
        if cached is not None:
            created_at, ttl, result = cached
            if self._now() - created_at <= ttl:
                self._values.move_to_end(key)
                return result
            self._values.pop(key)

        pending_key = (self._generation, key)
        task = self._pending.get(pending_key)
        if task is None:
            if len(self._pending) >= self._max_pending:
                # Keep shared state bounded without refusing unrelated searches.
                return await self._load_and_save(pending_key, load)
            task = asyncio.create_task(self._load_and_save(pending_key, load))
            self._pending[pending_key] = task
            task.add_done_callback(lambda completed: self._finish(pending_key, completed))
        # A cancelled Telegram request must not cancel another caller's read.
        return await asyncio.shield(task)

    async def cancel_pending(self):
        """Drain shared tasks before shutting down the database worker."""
        self.invalidate()
        tasks = tuple(self._pending.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _load_and_save(self, pending_key, load):
        generation, key = pending_key
        epoch = self._empties_epoch
        result = await load()
        if generation == self._generation:
            ttl = self._ttl
            if self._empty_ttl and epoch == self._empties_epoch and self._is_empty(result):
                ttl = self._empty_ttl
            self._values[key] = (self._now(), ttl, result)
            self._values.move_to_end(key)
            while len(self._values) > self._capacity:
                self._values.popitem(last=False)
        return result

    def _finish(self, pending_key, task):
        self._pending.pop(pending_key, None)
        # Consume the exception even if every caller cancelled. Awaiters still
        # receive the original exception; the failed result is never cached.
        if not task.cancelled():
            task.exception()
