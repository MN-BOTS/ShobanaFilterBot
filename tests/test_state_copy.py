"""Copying the bot's own database (users, chats, settings) to a new cluster."""

from unittest import IsolatedAsyncioTestCase, TestCase

from pymongo.errors import BulkWriteError

from database.state_copy import collection_names, copy_collection, copy_database


class Cursor:
    def __init__(self, docs):
        self._docs = docs

    def sort(self, field, direction):
        self._docs = sorted(self._docs, key=lambda doc: doc['_id'], reverse=direction < 0)
        return self

    def limit(self, value):
        self._docs = self._docs[:value]
        return self

    async def to_list(self, length=None):
        return [dict(doc) for doc in self._docs]


class IndexCursor:
    """What Motor returns: an awaitable that yields the rows."""

    def __init__(self, rows):
        self.rows = list(rows)

    def __aiter__(self):
        async def walk():
            for row in self.rows:
                yield row
        return walk()


class Collection:
    def __init__(self, name, docs=(), indexes=()):
        self.name = name
        self.docs = {doc['_id']: dict(doc) for doc in docs}
        self.indexes = list(indexes)
        self.fail = None

    def find(self, query=None):
        docs = list(self.docs.values())
        ceiling = ((query or {}).get('_id') or {}).get('$gt')
        if ceiling is not None:
            docs = [doc for doc in docs if doc['_id'] > ceiling]
        return Cursor(docs)

    async def insert_many(self, docs, ordered=False):
        if self.fail:
            raise self.fail
        duplicates = [doc for doc in docs if doc['_id'] in self.docs]
        for doc in docs:
            self.docs[doc['_id']] = dict(doc)
        if duplicates:
            raise BulkWriteError({'writeErrors': [{'code': 11000}] * len(duplicates)})

    async def list_indexes(self):
        return IndexCursor(self.indexes)

    async def create_index(self, key, name=None, **options):
        self.indexes.append({'name': name, 'key': dict(key), **options})


class Database:
    def __init__(self, collections):
        self._collections = {col.name: col for col in collections}

    def __getitem__(self, name):
        return self._collections.setdefault(name, Collection(name))

    async def list_collections(self):
        rows = [{'name': name, 'type': 'collection'} for name in self._collections]
        rows.append({'name': 'system.profile', 'type': 'collection'})
        rows.append({'name': 'a_view', 'type': 'view'})
        return IndexCursor(rows)


def user(ident):
    return {'_id': ident, 'id': ident, 'first_name': f'user {ident}'}


class NamesTest(IsolatedAsyncioTestCase):
    async def test_system_collections_views_and_the_catalog_are_skipped(self):
        database = Database([Collection('users'), Collection('mn_files')])
        names = await collection_names(database, skip={'mn_files'})
        self.assertEqual(names, ['users'])


class CopyTest(IsolatedAsyncioTestCase):
    async def test_every_document_arrives_with_its_indexes(self):
        source = Collection('users', [user(1), user(2), user(3)],
                            indexes=[{'_id_': 1}, {'name': 'id_1', 'key': {'id': 1}, 'unique': True}])
        source.indexes = [{'name': '_id_', 'key': {'_id': 1}},
                          {'name': 'id_1', 'key': {'id': 1}, 'unique': True}]
        target = Collection('users')
        result = await copy_collection(source, target, batch=2)
        self.assertEqual(result['copied'], 3)
        self.assertEqual(sorted(target.docs), [1, 2, 3])
        self.assertIn({'name': 'id_1', 'key': {'id': 1}, 'unique': True}, target.indexes)
        self.assertEqual(len(target.indexes), 1)          # _id_ is not recreated

    async def test_running_it_again_copies_nothing_new(self):
        source = Collection('users', [user(1), user(2)])
        target = Collection('users', [user(1)])
        result = await copy_collection(source, target)
        self.assertEqual((result['copied'], result['duplicates']), (1, 1))

    async def test_a_real_write_error_is_raised(self):
        source = Collection('users', [user(1)])
        target = Collection('users')
        target.fail = BulkWriteError({'writeErrors': [{'code': 121}]})
        with self.assertRaises(BulkWriteError):
            await copy_collection(source, target)


class DatabaseCopyTest(IsolatedAsyncioTestCase):
    async def test_every_collection_is_copied_except_the_catalog(self):
        source = Database([Collection('users', [user(1), user(2)]),
                           Collection('config', [{'_id': 'runtime_config', 'value': {}}]),
                           Collection('mn_files', [{'_id': 'file1'}])])
        target = Database([])
        result = await copy_database(source, target, skip={'mn_files'})
        self.assertEqual(sorted(result), ['config', 'users'])
        self.assertEqual(len(target['users'].docs), 2)
        self.assertEqual(len(target['config'].docs), 1)
        self.assertEqual(len(target['mn_files'].docs), 0)

    async def test_one_broken_collection_does_not_stop_the_others(self):
        source = Database([Collection('users', [user(1)]), Collection('groups', [user(2)])])
        target = Database([])
        target['groups'].fail = BulkWriteError({'writeErrors': [{'code': 121}]})
        result = await copy_database(source, target, skip={'mn_files'})
        self.assertTrue(result['groups'].get('error'))
        self.assertEqual(result['users']['copied'], 1)
        self.assertEqual(len(target['users'].docs), 1)

    async def test_progress_is_reported_per_collection(self):
        source = Database([Collection('users', [user(1), user(2)])])
        seen = []
        await copy_database(source, Database([]), skip=set(),
                            progress=lambda name, copied, dupes: seen.append((name, copied)))
        self.assertEqual(seen[-1], ('users', 2))
