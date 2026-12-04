from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

from database.catalog_duplicates import DuplicatePlan, collection_ids, delete_duplicates, find_duplicates


class Cursor:
    def __init__(self, rows):
        self.rows = list(rows)
        self.close = AsyncMock()

    async def to_list(self, length):
        rows, self.rows = self.rows[:length], self.rows[length:]
        return rows


class Collection:
    name = 'files'

    def __init__(self, identity, ids):
        self.ids = set(ids)
        self.cursors = []
        self.database = SimpleNamespace(list_collections=AsyncMock(side_effect=lambda **_: Cursor(
            [{'info': {'uuid': identity}}] if identity else []
        )))
        self.delete_many = AsyncMock(side_effect=self._delete)
        self.find = MagicMock(side_effect=self._find)

    def _find(self, query, projection, **options):
        self.assert_projection = projection
        ids = self.ids.intersection(query['_id']['$in']) if '$in' in query['_id'] else {i for i in self.ids if i > query['_id']['$gt']}
        cursor = Cursor({'_id': file_id} for file_id in sorted(ids))
        self.cursors.append(cursor)
        return cursor

    def _delete(self, query, **options):
        matched = self.ids.intersection(query['_id']['$in'])
        self.ids.difference_update(matched)
        return SimpleNamespace(deleted_count=len(matched))


class CatalogDuplicatesTest(IsolatedAsyncioTestCase):
    async def test_keeps_routed_copy_or_first_legacy_copy_and_no_write_during_preview(self):
        cols = [Collection(1, ['A', 'B', 'X']), Collection(2, ['B', 'Y']), Collection(3, ['A', 'Z'])]
        plan = await find_duplicates(cols, target_shard=lambda _: 2)
        self.assertEqual(plan, DuplicatePlan((('A', 2, (0,)), ('B', 0, (1,))), 2, False))
        for col in cols:
            col.delete_many.assert_not_awaited()
            col.cursors[0].close.assert_awaited_once()
            self.assertEqual(col.find.call_args.args[1], {'_id': 1})
            self.assertEqual(col.find.call_args.kwargs['hint'], '_id_')

        invalidate = MagicMock()
        self.assertEqual(await delete_duplicates(cols, plan, (1, 2, 3), on_delete=invalidate), 2)
        self.assertEqual([col.ids for col in cols], [{'B', 'X'}, {'Y'}, {'A', 'Z'}])
        self.assertEqual(invalidate.call_count, 2)

    async def test_cap_and_missing_keeper_leave_remaining_copies_untouched(self):
        cols = [Collection(i, ['A']) for i in range(1, 5)]
        plan = await find_duplicates(cols, target_shard=lambda _: 0, max_copies=2)
        self.assertEqual(plan, DuplicatePlan((('A', 0, (1, 2)),), 2, True))
        cols[0].ids.clear()
        invalidate = MagicMock()
        self.assertEqual(await delete_duplicates(cols, plan, (1, 2, 3, 4), on_delete=invalidate), 0)
        self.assertEqual([col.ids for col in cols], [set(), {'A'}, {'A'}, {'A'}])
        invalidate.assert_not_called()

    async def test_aliases_and_changed_collection_id_block_cleanup(self):
        cols = [Collection(1, ['A']), Collection(1, ['A'])]
        with self.assertRaisesRegex(ValueError, 'distinct collection'):
            await collection_ids(cols)
        cols = [Collection(1, ['A']), Collection(3, ['A'])]
        with self.assertRaisesRegex(ValueError, 'identities changed'):
            await delete_duplicates(cols, DuplicatePlan((('A', 0, (1,)),), 1, False), (1, 2), on_delete=MagicMock())
        for col in cols:
            col.delete_many.assert_not_awaited()

    async def test_complete_groups_and_resume_after_batch_boundary(self):
        cols = [Collection(i, ['A', 'B', 'C']) for i in range(1, 5)]
        scanned = []
        async def progress(count):
            scanned.append(count)
        first = await find_duplicates(cols, lambda _: 0, max_copies=2, whole_groups=True, on_scan=progress)
        self.assertEqual(first.copies, 3)  # Never split a file's copies across pages.
        self.assertEqual(first.groups[0], ('A', 0, (1, 2, 3)))
        self.assertEqual(scanned, [4])
        await delete_duplicates(cols, first, (1, 2, 3, 4), on_delete=MagicMock())
        second = await find_duplicates(cols, lambda _: 0, max_copies=2, whole_groups=True, after='A')
        self.assertEqual(second.groups[0][0], 'B')
        await delete_duplicates(cols, second, (1, 2, 3, 4), on_delete=MagicMock())
        third = await find_duplicates(cols, lambda _: 0, max_copies=2, whole_groups=True, after='B')
        self.assertEqual(third.groups[0][0], 'C')
