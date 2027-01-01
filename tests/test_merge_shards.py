"""Search results from several databases while a copy of the catalog exists."""

from unittest import IsolatedAsyncioTestCase, TestCase

from test_catalog_search import load_catalog, media, shard

CATALOG = load_catalog(mongo=True)
merge_shard_docs = CATALOG.merge_shard_docs


def doc(ident, created):
    return {'_id': ident, 'file_name': f'file {ident}', 'created_at': created}


class MergeTest(TestCase):
    def test_newest_first_across_databases(self):
        parts = [[doc('a', 10), doc('c', 30)], [doc('b', 20)]]
        self.assertEqual([d['_id'] for d in merge_shard_docs(parts)], ['c', 'b', 'a'])

    def test_the_same_file_in_two_databases_is_shown_once(self):
        self.assertEqual(len(merge_shard_docs([[doc('a', 10)], [doc('a', 10)]])), 1)

    def test_empty_databases_are_fine(self):
        self.assertEqual(merge_shard_docs([[], []]), [])
        self.assertEqual(len(merge_shard_docs([[doc('z', 1)], []])), 1)


class SearchTest(IsolatedAsyncioTestCase):
    async def test_a_page_does_not_repeat_a_file_held_by_both_databases(self):
        duplicate = media('BAADAgADt3oABi5qAAYWBA', 100)
        first, second = shard([duplicate]), shard([dict(duplicate)])
        CATALOG._mongo_collections = [first, second]
        CATALOG.MONGO_SHARD_COUNT = 2
        CATALOG._SEARCH_CACHE.invalidate()

        files, _next, _total = await CATALOG.get_search_results('sample', fast=True)

        self.assertEqual([file.file_id for file in files], ['BAADAgADt3oABi5qAAYWBA'])


class AddDatabaseTest(TestCase):
    """An admin can paste the same URI twice without doubling every search."""

    def test_a_database_is_staged_once_and_never_served(self):
        catalog = load_catalog(mongo=True)
        before = len(catalog.mongo_collections())
        self.assertIsNotNone(catalog.add_shard('mongodb://127.0.0.1:1/new?connect=false',
                                               'catalog'))
        self.assertIsNone(catalog.add_shard('mongodb://127.0.0.1:1/new?connect=false',
                                            'catalog'))
        self.assertEqual(len(catalog.staging_collections()), 1)
        # searches and new files keep using the environment databases only
        self.assertEqual(len(catalog.mongo_collections()), before)

    def test_a_configured_database_is_not_added_again(self):
        catalog = load_catalog(mongo=True)
        self.assertIsNone(catalog.add_shard('mongodb://127.0.0.1/?connect=false', 'catalog'))


class StagingTest(IsolatedAsyncioTestCase):
    """A copy target must not receive new files or answer searches."""

    async def test_writes_ignore_a_staged_database(self):
        catalog = load_catalog(mongo=True)
        catalog.add_shard('mongodb://127.0.0.1:1/new?connect=false', 'catalog')
        for _ in range(3):
            collection = catalog._next_write_collection()
            self.assertIs(collection, catalog.mongo_collections()[0])

    async def test_a_search_does_not_read_a_staged_database(self):
        catalog = load_catalog(mongo=True)
        catalog.add_shard('mongodb://127.0.0.1:1/new?connect=false', 'catalog')
        self.assertEqual(len(catalog.mongo_collections()), 1)
        self.assertEqual(len(catalog.staging_collections()), 1)
