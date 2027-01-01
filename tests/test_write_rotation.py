"""New files are spread one by one over the databases that still accept writes."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from pymongo.errors import OperationFailure

from test_catalog_search import load_catalog

FULL = OperationFailure('you are over your space quota, using 520 MB of 512 MB', 8000)


def media(name):
    return SimpleNamespace(file_id='BAADAgADt3oABi5qAAYWBA', file_name=name,
                           file_size=42, file_type='video', mime_type='video/mp4',
                           caption=None)


def shard(error=None):
    col = MagicMock()
    col.insert_one = AsyncMock(side_effect=error)
    return col


class RotationTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.catalog = load_catalog(mongo=True)
        self.catalog._SEARCH_CACHE.invalidate()

    async def test_each_file_goes_to_the_next_database(self):
        first, second, third = shard(), shard(), shard()
        self.catalog._mongo_collections = [first, second, third]
        for index in range(6):
            await self.catalog.save_file(media(f'file{index}.mkv'))
        for col in (first, second, third):
            self.assertEqual(col.insert_one.await_count, 2)

    async def test_a_full_database_is_skipped_until_it_may_have_room(self):
        full, spare = shard(FULL), shard()
        self.catalog._mongo_collections = [full, spare]
        self.catalog._shard_full_until.clear()
        for index in range(4):
            await self.catalog.save_file(media(f'file{index}.mkv'))
        self.assertEqual(full.insert_one.await_count, 1)   # only the first attempt
        self.assertEqual(spare.insert_one.await_count, 4)  # everything else

    async def test_every_database_full_still_reports_a_failure(self):
        first, second = shard(FULL), shard(FULL)
        self.catalog._mongo_collections = [first, second]
        self.catalog._shard_full_until.clear()
        self.assertEqual(await self.catalog.save_file(media('x.mkv')), (False, 2))
