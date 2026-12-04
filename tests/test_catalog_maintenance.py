from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from database.catalog_stream import iter_unique_catalog
from database.duplicate_review import review_candidates


class Cursor:
    def __init__(self, rows):
        self.rows = list(rows)
        self.close = AsyncMock()

    def limit(self, length):
        self.rows = self.rows[:length]
        return self

    async def to_list(self, length):
        rows, self.rows = self.rows[:length], self.rows[length:]
        return rows


class Collection:
    def __init__(self, rows, indexed=True):
        self.rows = rows
        self.cursors = []
        self.indexed = indexed
        self.queries = []

    async def index_information(self):
        return {'review': {'key': [('file_name', 1), ('file_size', 1), ('_id', 1)]}} if self.indexed else {}

    def find(self, query, projection, **options):
        self.queries.append((query, projection, options))
        if options['hint'] == '_id_':
            rows = sorted((row for row in self.rows if row['_id'] > query['_id']['$gt']), key=lambda row: row['_id'])
        else:
            rows = sorted(self.rows, key=lambda row: (row['file_name'], row['file_size'], row['_id']))
            if '$or' in query:
                term = query['$or'][2]
                after = (term['file_name'], term['file_size'], term['_id']['$gt'])
                rows = [row for row in rows if (row['file_name'], row['file_size'], row['_id']) > after]
        cursor = Cursor(rows)
        self.cursors.append(cursor)
        return cursor


class CatalogMaintenanceTest(IsolatedAsyncioTestCase):
    async def test_stream_pages_in_order_deduplicates_ids_and_closes_cursors(self):
        cols = [Collection([{'_id': x, 'file_name': x} for x in ('A', 'C', 'E')]),
                Collection([{'_id': x, 'file_name': x} for x in ('B', 'C', 'D')])]
        files = [row['_id'] async for row in iter_unique_catalog(cols, batch_size=2)]
        self.assertEqual(files, list('ABCDE'))
        self.assertTrue(all(cursor.close.await_count == 1 for col in cols for cursor in col.cursors))
        self.assertTrue(all(query[2]['hint'] == '_id_' for col in cols for query in col.queries))

    async def test_review_needs_index_and_reports_distinct_ids_not_exact_copies(self):
        row = lambda i, n, s: {'_id': i, 'file_name': n, 'file_size': s}
        cols = [Collection([row('A', 'Movie', 10), row('B', 'Movie', 10), row('D', 'Other', 5)]),
                Collection([row('A', 'Movie', 10), row('C', 'Movie', 10)])]
        found, scanned, partial = await review_candidates(cols)
        self.assertEqual(found, [('Movie', 10, ('A', 'B', 'C'), 3)])
        self.assertEqual(scanned, 5)
        self.assertFalse(partial)
        self.assertTrue(all(c.close.await_count == 1 for col in cols for c in col.cursors))
        with self.assertRaisesRegex(ValueError, 'index'):
            await review_candidates([Collection([], indexed=False)])

    async def test_review_continuation_preserves_group_across_page_boundary(self):
        rows = [{'_id': x, 'file_name': 'Movie', 'file_size': 10} for x in ('A', 'B', 'C')]
        cols = [Collection(rows)]
        first, _, checkpoint = await review_candidates(cols, max_records=2)
        self.assertEqual(first, [])
        self.assertIsNotNone(checkpoint)
        second, _, final = await review_candidates(cols, max_records=2, after=checkpoint[0], carry=checkpoint[1])
        self.assertEqual(second, [('Movie', 10, ('A', 'B', 'C'), 3)])
        self.assertIsNone(final)
