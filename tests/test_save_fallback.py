"""A full media database must not lose the file that is being indexed."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from pymongo.errors import DuplicateKeyError, OperationFailure

from test_catalog_search import load_catalog

FULL = OperationFailure('you are over your space quota, using 520 MB of 512 MB', 8000)


def media():
    return SimpleNamespace(file_id='BAADAgADt3oABi5qAAYWBA', file_name='Movie.mkv',
                           file_size=42, file_type='video', mime_type='video/mp4',
                           caption=None)


def shard(error=None):
    col = MagicMock()
    col.insert_one = AsyncMock(side_effect=error)
    return col


class SaveTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.catalog = load_catalog(mongo=True)
        self.catalog._SEARCH_CACHE.invalidate()

    async def test_a_full_database_hands_the_file_to_another(self):
        full, spare = shard(FULL), shard()
        self.catalog._mongo_collections = [full, spare]
        self.catalog._target_collection = lambda file_id: full
        saved, code = await self.catalog.save_file(media())
        self.assertEqual((saved, code), (True, 1))
        spare.insert_one.assert_awaited_once()

    async def test_every_database_full_is_reported(self):
        first, second = shard(FULL), shard(FULL)
        self.catalog._mongo_collections = [first, second]
        self.catalog._target_collection = lambda file_id: first
        self.assertEqual(await self.catalog.save_file(media()), (False, 2))

    async def test_a_file_already_on_another_database_counts_as_duplicate(self):
        full = shard(FULL)
        doubled = shard(DuplicateKeyError('E11000 duplicate key'))
        self.catalog._mongo_collections = [full, doubled]
        self.catalog._target_collection = lambda file_id: full
        self.assertEqual(await self.catalog.save_file(media()), (False, 0))

    async def test_other_write_errors_are_not_hidden(self):
        broken, spare = shard(OperationFailure('not authorized', 13)), shard()
        self.catalog._mongo_collections = [broken, spare]
        self.catalog._target_collection = lambda file_id: broken
        self.assertEqual(await self.catalog.save_file(media()), (False, 2))
        spare.insert_one.assert_not_awaited()
