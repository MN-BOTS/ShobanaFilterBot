import asyncio
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from database.search_cache import SearchCache


class SearchCacheTest(IsolatedAsyncioTestCase):
    async def test_concurrent_identical_searches_load_once(self):
        cache = SearchCache()
        entered, release = asyncio.Event(), asyncio.Event()

        async def run_search():
            entered.set()
            await release.wait()
            return 'page'

        load = AsyncMock(side_effect=run_search)
        tasks = [asyncio.create_task(cache.get_or_load('title', load)) for _ in range(10)]
        await entered.wait()
        release.set()
        self.assertEqual(await asyncio.gather(*tasks), ['page'] * 10)
        self.assertEqual(await cache.get_or_load('title', load), 'page')
        load.assert_awaited_once()

    async def test_invalidation_does_not_join_or_cache_old_search(self):
        cache = SearchCache()
        entered, release = asyncio.Event(), asyncio.Event()

        async def stale_load():
            entered.set()
            await release.wait()
            return 'old page'

        old = asyncio.create_task(cache.get_or_load('title', stale_load))
        await entered.wait()
        cache.invalidate()
        load = AsyncMock(return_value='new page')
        self.assertEqual(await cache.get_or_load('title', load), 'new page')
        release.set()
        self.assertEqual(await old, 'old page')
        self.assertEqual(await cache.get_or_load('title', load), 'new page')
        load.assert_awaited_once()

    async def test_cancelled_waiter_does_not_cancel_shared_read(self):
        cache = SearchCache()
        entered, release = asyncio.Event(), asyncio.Event()

        async def run_search():
            entered.set()
            await release.wait()
            return 'page'

        load = AsyncMock(side_effect=run_search)
        first = asyncio.create_task(cache.get_or_load('title', load))
        await entered.wait()
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        release.set()
        self.assertEqual(await cache.get_or_load('title', load), 'page')
        load.assert_awaited_once()

    async def test_shutdown_cancels_shared_reads(self):
        cache = SearchCache()
        entered = asyncio.Event()

        async def run_search():
            entered.set()
            await asyncio.Future()

        waiter = asyncio.create_task(cache.get_or_load('title', run_search))
        await entered.wait()
        await cache.cancel_pending()
        with self.assertRaises(asyncio.CancelledError):
            await waiter

    async def test_failure_is_not_cached(self):
        cache = SearchCache()
        load = AsyncMock(side_effect=[RuntimeError('database unavailable'), 'page'])
        with self.assertRaisesRegex(RuntimeError, 'database unavailable'):
            await cache.get_or_load('title', load)
        self.assertEqual(await cache.get_or_load('title', load), 'page')
        self.assertEqual(load.await_count, 2)


class EmptyPageLifetimeTest(IsolatedAsyncioTestCase):
    """A rare title costs a full scan; its empty page is worth keeping."""

    def setUp(self):
        self.now = 1000.0

    def cache(self, **kwargs):
        return SearchCache(ttl=60, empty_ttl=300,
                           is_empty=lambda page: not page[0],
                           clock=lambda: self.now, **kwargs)

    def tick(self, seconds):
        self.now += seconds

    async def test_empty_page_outlives_a_normal_page(self):
        cache = self.cache()
        empty_load = AsyncMock(return_value=([], '', 0))
        full_load = AsyncMock(return_value=(['KGF'], 10, 40))
        await cache.get_or_load('rare', empty_load)
        await cache.get_or_load('common', full_load)
        self.tick(120)  # past ttl, inside empty_ttl
        self.assertEqual(await cache.get_or_load('rare', empty_load), ([], '', 0))
        await cache.get_or_load('common', full_load)
        empty_load.assert_awaited_once()
        self.assertEqual(full_load.await_count, 2)  # reloaded after its own ttl

    async def test_empty_page_expires_too(self):
        cache = self.cache()
        load = AsyncMock(return_value=([], '', 0))
        await cache.get_or_load('rare', load)
        self.tick(301)
        await cache.get_or_load('rare', load)
        self.assertEqual(load.await_count, 2)

    async def test_drop_empty_keeps_pages_with_results(self):
        cache = self.cache()
        empty_load = AsyncMock(return_value=([], '', 0))
        full_load = AsyncMock(return_value=(['KGF'], 10, 40))
        await cache.get_or_load('rare', empty_load)
        await cache.get_or_load('common', full_load)

        cache.drop_empty()

        empty_load.reset_mock()
        await cache.get_or_load('rare', empty_load)
        self.assertEqual(empty_load.await_count, 1)  # searched again
        await cache.get_or_load('common', full_load)
        self.assertEqual(full_load.await_count, 1)  # still cached

    async def test_insert_during_an_empty_read_does_not_pin_it(self):
        """A file indexed mid-search must be found by the next search."""
        cache = self.cache()
        entered, release = asyncio.Event(), asyncio.Event()

        async def slow_empty():
            entered.set()
            await release.wait()
            return [], '', 0

        load = AsyncMock(side_effect=slow_empty)
        waiter = asyncio.create_task(cache.get_or_load('rare', load))
        await entered.wait()
        cache.drop_empty()  # a file was just indexed
        release.set()
        await waiter

        self.tick(120)  # within empty_ttl, past the ordinary ttl
        reload = AsyncMock(return_value=(['New file'], 10, 1))
        self.assertEqual(await cache.get_or_load('rare', reload), (['New file'], 10, 1))
        reload.assert_awaited_once()

    async def test_plain_cache_is_unchanged(self):
        """Without empty_ttl every page keeps the configured lifetime."""
        cache = SearchCache(ttl=60, clock=lambda: self.now)
        load = AsyncMock(return_value=([], '', 0))
        await cache.get_or_load('rare', load)
        self.tick(61)
        await cache.get_or_load('rare', load)
        self.assertEqual(load.await_count, 2)
