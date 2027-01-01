"""Idle databases get a ping so the first search is not cold."""

import asyncio
from unittest import IsolatedAsyncioTestCase


class _DB:
    def __init__(self):
        self.pings = 0

    async def command(self, name):
        assert name == 'ping'
        self.pings += 1
        return {'ok': 1}


class _Col:
    def __init__(self, db):
        self.database = db


class _BrokenDB:
    async def command(self, name):
        raise RuntimeError('cluster asleep')


class _BrokenCol:
    def __init__(self):
        self.database = _BrokenDB()


class KeepWarmTest(IsolatedAsyncioTestCase):
    async def test_pings_every_database_and_survives_a_sleeping_one(self):
        from database.keep_warm import keep_warm

        good = _DB()
        cols = [_Col(good), _BrokenCol(), _Col(good)]
        task = asyncio.create_task(keep_warm(lambda: cols, interval=0.01))
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self.assertGreaterEqual(good.pings, 2)  # several rounds, two good shards
