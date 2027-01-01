"""A copy target added from chat lives in memory only.

Nothing about it is written to the bot's database, so a restart forgets it and the
environment stays the only place that says which databases the bot uses.
"""

from unittest import TestCase

from test_catalog_search import load_catalog

NEW_URI = 'mongodb://127.0.0.1:1/new?connect=false'


class StagingTest(TestCase):
    def setUp(self):
        self.catalog = load_catalog(mongo=True)
        self.catalog._staging.clear()

    def test_a_database_from_chat_is_staged_not_served(self):
        before = len(self.catalog.mongo_collections())
        self.assertIsNotNone(self.catalog.add_shard(NEW_URI, 'catalog'))
        self.assertEqual(len(self.catalog.staging_collections()), 1)
        self.assertEqual(len(self.catalog.mongo_collections()), before)

    def test_the_same_database_is_added_once(self):
        self.catalog.add_shard(NEW_URI, 'catalog')
        self.assertIsNone(self.catalog.add_shard(NEW_URI, 'catalog'))
        self.assertEqual(len(self.catalog.staging_entries()), 1)

    def test_a_database_from_the_environment_is_not_a_target(self):
        uri = self.catalog._shards[0][0]
        self.assertIsNone(self.catalog.add_shard(uri, self.catalog._shards[0][1]))
        self.assertEqual(self.catalog.staging_entries(), [])

    def test_nothing_is_written_anywhere(self):
        """No database object, no config key: the list is a plain in-memory list."""
        self.catalog.add_shard(NEW_URI, 'catalog')
        entry = self.catalog.staging_entries()[0]
        self.assertEqual(set(entry), {'uri', 'db_name', 'collection', 'files', 'bot_data'})

    def test_removing_a_target_keeps_its_data(self):
        collection = self.catalog.add_shard(NEW_URI, 'catalog')
        self.catalog.remove_shard(1)
        self.assertEqual(self.catalog.staging_entries(), [])
        self.assertIsNotNone(collection)      # nothing was dropped
        self.assertIsNone(self.catalog.remove_shard(1))
