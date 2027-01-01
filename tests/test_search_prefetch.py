"""Keeping the most searched titles warm."""

import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase

import search_prefetch as sp


class PopularTest(TestCase):
    def setUp(self):
        sp.COUNT.clear()

    def test_counts_ignore_noise_and_rank_by_frequency(self):
        for _ in range(3):
            sp.remember('KGF 2018')
        sp.remember('salt n pepper')
        sp.remember('kgf 2018')
        sp.remember('')          # empty
        sp.remember('a')         # too short to be a title
        self.assertEqual(sp.popular(), ['kgf 2018', 'salt n pepper'])

    def test_the_table_stays_bounded(self):
        for i in range(sp.TRACKED + 500):
            sp.remember(f'movie {i}')
        self.assertLessEqual(len(sp.COUNT), sp.TRACKED)

    def test_limit_is_respected(self):
        for i in range(30):
            for _ in range(i + 1):
                sp.remember(f'title {i}')
        self.assertEqual(len(sp.popular(5)), 5)
        self.assertEqual(sp.popular(5)[0], 'title 29')


class RefreshTest(IsolatedAsyncioTestCase):
    async def test_refresh_calls_the_real_search_and_survives_failures(self):
        sp.COUNT.clear()
        sp.remember('kgf 2018')
        sp.remember('innale')
        seen = []

        async def fetch(query):
            seen.append(query)
            if query == 'innale':
                raise RuntimeError('mongo hiccup')

        task = asyncio.create_task(sp.refresh(fetch, interval=0.01, limit=5, pause=0.001))
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self.assertIn('kgf 2018', seen)
        self.assertGreaterEqual(seen.count('kgf 2018'), 2)  # several rounds

    async def test_nothing_to_prefetch_is_harmless(self):
        sp.COUNT.clear()
        called = []

        async def fetch(query):
            called.append(query)

        task = asyncio.create_task(sp.refresh(fetch, interval=0.01, limit=5, pause=0.001))
        await asyncio.sleep(0.03)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self.assertEqual(called, [])
