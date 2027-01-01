"""Reclaiming space must be measurable and safe."""

from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock

from pymongo.errors import PyMongoError

from database.storage import (
    caption_search_enabled, drop_unused_index, report, strip_captions,
)


def collection(*, sizes=None, captions=('Some caption', 'Other'), total=1000, name='files'):
    col = MagicMock()
    col.name = name
    col.database = MagicMock()
    col.database.name = 'catalog'
    col.database.command = AsyncMock(return_value={
        'size': 320_000_000,
        'count': total,
        'indexSizes': sizes if sizes is not None else {
            '_id_': 27_000_000, 'created_at': 68_000_000, 'file_name': 80_000_000,
        },
    })
    col.index_information = AsyncMock(return_value={
        '_id_': {'key': [('_id', 1)]},
        'created_at': {'key': [('created_at', -1)]},
        'file_name': {'key': [('file_name', 1)]},
    })
    col.drop_index = AsyncMock()
    col.estimated_document_count = AsyncMock(return_value=total)
    cursor = MagicMock()
    cursor.to_list = AsyncMock(return_value=[{'caption': c} for c in captions])
    col.aggregate = MagicMock(return_value=cursor)
    return col


class ReportTest(IsolatedAsyncioTestCase):
    async def test_sizes_and_caption_estimate(self):
        col = collection(captions=('1234567890', '1234567890'), total=1000)
        rows = await report([col])
        self.assertEqual(rows[0]['data'], 320_000_000)
        self.assertEqual(sorted(rows[0]['indexes']), ['_id_', 'created_at', 'file_name'])
        self.assertEqual(rows[0]['caption_bytes'], 10_000)  # 10 bytes × 1000 files

    async def test_a_shard_that_refuses_stats_does_not_break_the_report(self):
        col = collection()
        col.database.command = AsyncMock(side_effect=PyMongoError('nope'))
        rows = await report([col])
        self.assertIn('nope', rows[0]['error'])


class DropUnusedIndexTest(IsolatedAsyncioTestCase):
    async def test_only_the_unused_index_is_dropped_and_counted(self):
        col = collection()
        result = await drop_unused_index([col])
        col.drop_index.assert_awaited_once_with('file_name')
        self.assertEqual(result['freed'], 80_000_000)
        self.assertEqual(result['dropped'], ['files'])
        self.assertEqual(result['errors'], [])

    async def test_a_collection_without_it_is_left_alone(self):
        col = collection(sizes={'_id_': 1, 'created_at': 2})
        col.index_information = AsyncMock(return_value={'_id_': {}, 'created_at': {}})
        result = await drop_unused_index([col])
        col.drop_index.assert_not_called()
        self.assertEqual(result['freed'], 0)


class StripCaptionsTest(IsolatedAsyncioTestCase):
    def paged(self, batches):
        col = MagicMock()
        col.name = 'files'
        cursor = MagicMock()
        cursor.sort.return_value = cursor
        cursor.limit.return_value = cursor
        cursor.to_list = AsyncMock(side_effect=batches)
        col.find = MagicMock(return_value=cursor)
        col.update_many = AsyncMock()
        return col

    async def test_captions_are_removed_in_batches(self):
        col = self.paged([[{'_id': 'a'}, {'_id': 'b'}], []])
        result = await strip_captions([col], batch=2, pause=0)
        self.assertEqual(result['documents'], 2)
        col.update_many.assert_awaited_once_with(
            {'_id': {'$in': ['a', 'b']}}, {'$unset': {'caption': ''}},
        )

    async def test_a_write_error_stops_that_shard_without_raising(self):
        col = self.paged([[{'_id': 'a'}]])
        col.update_many = AsyncMock(side_effect=PyMongoError('quota'))
        result = await strip_captions([col], batch=1, pause=0)
        self.assertEqual(result['documents'], 0)
        self.assertIn('quota', result['errors'][0])


class CaptionSafetyTest(TestCase):
    def test_captions_matter_when_they_are_searched(self):
        self.assertTrue(caption_search_enabled(True, None))

    def test_captions_matter_when_the_template_shows_them(self):
        self.assertTrue(caption_search_enabled(False, '{file_name}\n\n{file_caption}'))

    def test_captions_are_dead_weight_with_a_plain_template(self):
        self.assertFalse(caption_search_enabled(False, '{file_name}\n➡️ @channel'))
        self.assertFalse(caption_search_enabled(False, None))
