"""The /migrate copy fills the new databases in order and is safe to rerun."""

import asyncio
from unittest import IsolatedAsyncioTestCase, TestCase

from pymongo.errors import BulkWriteError

from database.migrate import (fill_steps, is_uri, looks_copied, mask_uri, move,
                              parse_uris, plan, render, size)


class UriTest(TestCase):
    def test_accepts_both_schemes_and_junk(self):
        self.assertTrue(is_uri('mongodb://a/b'))
        self.assertTrue(is_uri('  mongodb+srv://user:pass@cluster.mongodb.net/?x=1'))
        self.assertFalse(is_uri('https://example.com'))
        self.assertFalse(is_uri(''))

    def test_several_strings_in_one_message(self):
        text = ('mongodb+srv://u:p@one.mongodb.net/?x=1\n'
                'mongodb://u:p@two:27017, three.mongodb.net\n'
                '  mongodb+srv://u:p@one.mongodb.net/?x=1\n'
                'not a uri')
        self.assertEqual(parse_uris(text),
                         ['mongodb+srv://u:p@one.mongodb.net/?x=1',
                          'mongodb://u:p@two:27017'])

    def test_mask_never_leaks_the_password(self):
        masked = mask_uri('mongodb+srv://admin:s3cret@cluster0.abc.mongodb.net/?retryWrites=true')
        self.assertNotIn('s3cret', masked)
        self.assertIn('cluster0.abc.mongodb.net', masked)


class Cursor:
    def __init__(self, docs):
        self._docs = docs
        self._limit = len(docs)

    def sort(self, field, direction):
        self._docs = sorted(self._docs, key=lambda doc: doc.get(field), reverse=direction < 0)
        return self

    def limit(self, value):
        self._limit = value
        return self

    async def to_list(self, length=None):
        return [dict(doc) for doc in self._docs[:self._limit or len(self._docs)]]


class Database:
    def __init__(self, used=1000):
        self.used = used
        self.silent = False

    async def command(self, name, *args):
        if self.silent:
            await asyncio.sleep(10)
        return {'size': self.used, 'indexSizes': {'a': 10}, 'count': 3}


class Collection:
    def __init__(self, docs=(), name='mn_files', used=1000):
        self.docs = {doc['_id']: dict(doc) for doc in docs}
        self.name = name
        self.database = Database(used)
        self.fail_writes = None

    def find(self, query=None):
        query = query or {}
        docs = list(self.docs.values())
        ceiling = (query.get('_id') or {}).get('$gt')
        if ceiling is not None:
            docs = [doc for doc in docs if doc['_id'] > ceiling]
        return Cursor(docs)

    async def insert_many(self, docs, ordered=False):
        if self.fail_writes:
            raise self.fail_writes
        duplicates = [doc for doc in docs if doc['_id'] in self.docs]
        for doc in docs:
            self.docs[doc['_id']] = dict(doc)
        if duplicates:
            raise BulkWriteError({'writeErrors': [{'code': 11000}] * len(duplicates)})

    async def estimated_document_count(self):
        return len(self.docs)


def docs(*ids):
    return [{'_id': f'file{i}', 'file_name': f'movie {i}', 'file_id': f'file{i}'}
            for i in ids]


class MoveTest(IsolatedAsyncioTestCase):
    async def test_copies_every_document_and_keeps_the_id(self):
        source, target = Collection(docs(1, 2, 3)), Collection()
        result = await move(source, target, batch=2)
        self.assertEqual(result['moved'], 3)
        self.assertEqual(sorted(source.docs), ['file1', 'file2', 'file3'])  # untouched
        self.assertEqual(sorted(target.docs), ['file1', 'file2', 'file3'])
        self.assertEqual(target.docs['file2']['file_name'], 'movie 2')

    async def test_a_document_already_there_is_counted_not_failed(self):
        source, target = Collection(docs(1, 2)), Collection(docs(2))
        result = await move(source, target, batch=10)
        self.assertEqual((result['moved'], result['duplicates']), (1, 1))
        self.assertEqual(sorted(target.docs), ['file1', 'file2'])

    async def test_running_the_same_copy_twice_changes_nothing(self):
        source, target = Collection(docs(1, 2, 3)), Collection()
        await move(source, target, batch=10)
        again = await move(source, target, batch=10)
        self.assertEqual(again['moved'], 0)
        self.assertEqual(again['duplicates'], 3)
        self.assertEqual(len(target.docs), 3)

    async def test_stop_finishes_the_batch(self):
        source, target = Collection(docs(1, 2, 3, 4)), Collection()
        stop = asyncio.Event()
        result = await move(source, target, batch=2, stop=stop,
                            progress=lambda _: stop.set())
        self.assertTrue(result['stopped'])
        self.assertEqual(result['moved'], 2)
        self.assertEqual(len(source.docs), 4)          # nothing removed
        self.assertEqual(sorted(target.docs), ['file1', 'file2'])

    async def test_a_real_write_error_keeps_the_source(self):
        source, target = Collection(docs(1, 2)), Collection()
        target.fail_writes = BulkWriteError({'writeErrors': [{'code': 121}]})
        with self.assertRaises(BulkWriteError):
            await move(source, target, batch=10)
        self.assertEqual(sorted(source.docs), ['file1', 'file2'])


class SequentialMoveTest(IsolatedAsyncioTestCase):
    """What "Fill all" does: each target takes its share, in order."""

    async def test_files_flow_through_the_targets_in_order(self):
        source = Collection(docs(*range(10)))
        first, second = Collection(), Collection()
        slots = [{'label': 2, 'take': 6}, {'label': 3, 'take': 6}]
        moved, after = [], None
        for slot, target in zip(slots, (first, second)):
            result = await move(source, target, limit=slot['take'], after=after)
            moved.append(result['moved'])
            after = result['last_id']
        self.assertEqual(moved, [6, 4])          # the second target gets the rest
        self.assertEqual(len(source.docs), 10)   # the source is never emptied
        self.assertEqual(len(first.docs), 6)
        self.assertEqual(len(second.docs), 4)
        self.assertEqual(set(first.docs) | set(second.docs),
                         {doc['_id'] for doc in docs(*range(10))})


class FillStepsTest(TestCase):
    """Every file of the old databases, in turns across the new ones."""

    def rows(self, files, used, free, label):
        return {'label': label, 'files': files, 'used': used, 'free': free,
                'error': '', 'fatal': False}

    def test_the_new_databases_are_filled_in_turns(self):
        sources = [self.rows(5000, 500000, 0, 1)]        # 100 B per file
        targets = [self.rows(0, 0, 1000000, 4), self.rows(0, 0, 1000000, 5)]
        plan = fill_steps(sources, targets, chunk=1000)
        # 1000 on #4, 1000 on #5, 1000 on #4, ... five turns in total
        self.assertEqual([(s['source'], s['target'], s['take']) for s in plan['steps']],
                         [(1, 4, 1000), (1, 5, 1000), (1, 4, 1000),
                          (1, 5, 1000), (1, 4, 1000)])
        self.assertEqual(plan['copied'], 5000)
        self.assertEqual(plan['left_over'], 0)

    def test_the_next_source_continues_after_the_first(self):
        sources = [self.rows(2000, 200000, 0, 1), self.rows(2000, 200000, 0, 2)]
        targets = [self.rows(0, 0, 1000000, 4), self.rows(0, 0, 1000000, 5)]
        plan = fill_steps(sources, targets, chunk=1000)
        self.assertEqual([(s['source'], s['target']) for s in plan['steps']],
                         [(1, 4), (1, 5), (2, 4), (2, 5)])

    def test_a_target_that_fills_up_is_skipped_from_then_on(self):
        sources = [self.rows(4000, 400000, 0, 1)]
        targets = [self.rows(0, 0, 17000, 4),          # ~144 files at 100 B
                   self.rows(0, 0, 1000000, 5)]
        plan = fill_steps(sources, targets, chunk=1000)
        self.assertEqual(plan['steps'][0], {'source': 1, 'target': 4, 'take': 144})
        self.assertTrue(all(step['target'] == 5 for step in plan['steps'][1:]))
        self.assertEqual(plan['copied'], 4000)

    def test_a_resumed_copy_continues_the_rotation(self):
        sources = [self.rows(4000, 400000, 0, 1)]
        targets = [self.rows(0, 0, 1000000, 4), self.rows(0, 0, 1000000, 5),
                   self.rows(0, 0, 1000000, 6)]
        plan = fill_steps(sources, targets, chunk=1000, pointer=2)
        # #6 first, then #4, then #5, wrapping around
        self.assertEqual([step['target'] for step in plan['steps'][:4]], [6, 4, 5, 6])

    def test_a_bigger_pointer_wraps(self):
        sources = [self.rows(2000, 200000, 0, 1)]
        targets = [self.rows(0, 0, 1000000, 4), self.rows(0, 0, 1000000, 5)]
        plan = fill_steps(sources, targets, chunk=1000, pointer=5)
        self.assertEqual([step['target'] for step in plan['steps']], [5, 4])

    def test_files_that_do_not_fit_are_reported(self):
        plan = fill_steps([self.rows(1000, 100000, 0, 1)],
                          [self.rows(0, 0, 10000, 2)], chunk=1000)
        self.assertEqual(plan['copied'], 85)
        self.assertEqual(plan['left_over'], 915)

    def test_broken_or_unknown_targets_are_skipped(self):
        sources = [self.rows(10, 1000, 0, 1)]
        self.assertEqual(fill_steps(sources, [self.rows(0, 0, 0, 2)])['steps'], [])
        broken = {'label': 3, 'files': 0, 'used': 0, 'free': 999, 'error': 'timeout',
                  'fatal': True}
        self.assertEqual(fill_steps(sources, [broken])['steps'], [])
        self.assertEqual(fill_steps([self.rows(0, 0, 0, 1)],
                                    [self.rows(0, 0, 9, 2)])['steps'], [])


class LooksCopiedTest(TestCase):
    """A database that is marked done must really hold part of the catalog."""

    def test_a_filled_target_counts(self):
        self.assertTrue(looks_copied(900_000, 2_600_000))

    def test_an_emptied_or_replaced_target_does_not(self):
        self.assertFalse(looks_copied(1, 2_600_000))
        self.assertFalse(looks_copied(0, 2_600_000))

    def test_no_source_files_means_no_verdict(self):
        self.assertFalse(looks_copied(0, 0))


class PlanTest(IsolatedAsyncioTestCase):
    async def test_plan_and_message(self):
        rows = await plan([Collection(docs(1), used=100)], cap_bytes=600)
        self.assertEqual((rows[0]['files'], rows[0]['used'], rows[0]['free']), (3, 110, 490))
        text = render(rows, 600)
        self.assertIn('3 files', text)
        self.assertIn('490 B free', text)
        self.assertNotIn('new', text)

    async def test_a_database_near_its_limit_is_flagged(self):
        rows = await plan([Collection(docs(1), used=550)], cap_bytes=600)
        self.assertIn('⚠️ 93% full', render(rows, 600))
        self.assertNotIn('⚠️', render(rows, 6000))

    async def test_new_databases_are_marked(self):
        rows = await plan([Collection(docs(1)), Collection()], cap_bytes=600)
        self.assertIn('· new', render(rows, 600, serving=1))

    async def test_a_silent_database_does_not_hide_the_others(self):
        slow = Collection(docs(1))
        slow.database.silent = True
        rows = await plan([slow, Collection(docs(1))], cap_bytes=600, timeout=0.05)
        self.assertTrue(rows[0]['fatal'])
        self.assertIn('did not answer', rows[0]['error'])
        self.assertEqual(rows[1]['files'], 3)

    def test_sizes(self):
        self.assertEqual(size(536870912), '512 MB')
        self.assertEqual(size(1024 ** 3), '1.00 GB')
