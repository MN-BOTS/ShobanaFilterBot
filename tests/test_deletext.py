"""/deletext scans one cluster by its URL and drops the text indexes in it."""

import asyncio
from unittest import IsolatedAsyncioTestCase

from database import storage


class Index:
    def __init__(self, key):
        self.key = key


class Collection:
    def __init__(self, indexes=None, dropped=None):
        self.indexes = indexes or {}
        self.dropped = dropped if dropped is not None else []

    async def index_information(self):
        return dict(self.indexes)

    async def drop_index(self, name):
        if name not in self.indexes:
            raise RuntimeError('no such index')
        self.dropped.append(name)
        self.indexes.pop(name)


class Database:
    def __init__(self, collections, sizes=None, silent=False):
        self.collections = collections
        self.sizes = sizes or {}
        self.silent = silent

    async def list_collection_names(self):
        if self.silent:
            await asyncio.sleep(10)
        return list(self.collections)

    async def command(self, name, *args):
        if self.silent:
            await asyncio.sleep(10)
        return {'indexSizes': self.sizes.get(args[0], {})}

    def __getitem__(self, name):
        return self.collections[name]


class Client:
    def __init__(self, databases):
        self.databases = databases

    async def list_database_names(self):
        return list(self.databases)

    def __getitem__(self, name):
        return self.databases[name]


TEXT = {'key': [('file_name', 'text')]}
BTREE = {'key': [('file_name', 1)]}


def client(*names, sizes=None, with_text=True, silent=()):
    databases = {}
    for name in names:
        collection = Collection({'file_name_text': TEXT} if with_text else
                                {'file_name_1': BTREE})
        databases[name] = Database({collection_name(name): collection},
                                   sizes=dict(sizes or {}), silent=name in silent)
    return Client(databases), databases


def collection_name(database):
    return 'mn_files'


class ScanTest(IsolatedAsyncioTestCase):
    async def test_every_database_on_the_cluster_is_listed(self):
        cluster, _databases = client('Cluster0', 'Cluster1', 'Cluster2')
        rows = await storage.scan_cluster(cluster)
        self.assertEqual([row['name'] for row in rows],
                         ['Cluster0', 'Cluster1', 'Cluster2'])
        self.assertTrue(all(row['text'] for row in rows))

    async def test_system_databases_are_skipped(self):
        cluster, _ = client('admin', 'local', 'config', 'Cluster0')
        rows = await storage.scan_cluster(cluster)
        self.assertEqual([row['name'] for row in rows], ['Cluster0'])

    async def test_a_database_without_a_text_index_says_so(self):
        cluster, _ = client('Cluster0', with_text=False)
        rows = await storage.scan_cluster(cluster)
        self.assertEqual(rows[0]['text'], [])

    async def test_the_index_size_is_reported(self):
        cluster, _ = client('Cluster0',
                            sizes={'mn_files': dict([('file_name_text', 190_000_000)])})
        rows = await storage.scan_cluster(cluster)
        self.assertEqual(rows[0]['freed'], 190_000_000)

    async def test_a_silent_database_does_not_hide_the_others(self):
        cluster, _ = client('Slow', 'Cluster1', silent=('Slow',))
        rows = await storage.scan_cluster(cluster, timeout=0.05)
        self.assertIn('did not answer', rows[0]['error'])
        self.assertTrue(rows[1]['text'])

    async def test_a_cluster_that_never_answers_raises(self):
        cluster = Client({})
        cluster.list_database_names = self.slow
        with self.assertRaises(TimeoutError):
            await storage.scan_cluster(cluster, timeout=0.05)

    async def slow(self):
        await asyncio.sleep(10)
        return []


class DropTest(IsolatedAsyncioTestCase):
    async def test_every_text_index_is_dropped_and_counted(self):
        sizes = {'mn_files': {'file_name_text': 190_000_000}}
        cluster, databases = client('Cluster0', 'Cluster1', sizes=sizes)
        rows = await storage.scan_cluster(cluster)
        seen = []
        result = await storage.drop_text_indexes_in(
            cluster, rows, lambda row, item, freed: seen.append((row['name'], freed)))
        self.assertEqual(len(result['dropped']), 2)
        self.assertEqual(result['freed'], 380_000_000)
        self.assertEqual([name for name, _ in seen], ['Cluster0', 'Cluster1'])
        self.assertEqual(databases['Cluster0']['mn_files'].dropped, ['file_name_text'])

    async def test_run_twice_drops_nothing(self):
        cluster, databases = client('Cluster0')
        rows = await storage.scan_cluster(cluster)
        await storage.drop_text_indexes_in(cluster, rows)
        again = await storage.scan_cluster(cluster)
        self.assertEqual(again[0]['text'], [])
        self.assertEqual(await storage.drop_text_indexes_in(cluster, again),
                         {'freed': 0, 'dropped': [], 'errors': []})

    async def test_a_silent_database_is_not_touched(self):
        cluster, _ = client('Slow', silent=('Slow',))
        rows = await storage.scan_cluster(cluster, timeout=0.05)
        self.assertEqual(await storage.drop_text_indexes_in(cluster, rows),
                         {'freed': 0, 'dropped': [], 'errors': []})


def load_plugin():
    """Import /deletext against stubbed bot modules, to check its rendering."""
    import importlib
    import sys
    from types import ModuleType, SimpleNamespace
    from unittest.mock import MagicMock

    info = ModuleType('info')
    info.ADMINS = [7]
    info.COLLECTION_NAME = 'mn_files'

    database_migrate = ModuleType('database.migrate')
    database_migrate.parse_uris = lambda text: (
        [text.strip()] if text.strip().startswith('mongodb') else [])
    database_migrate.mask_uri = lambda uri: 'cluster0.abc.mongodb.net'
    storage_module = ModuleType('database.storage')
    storage_module.size = storage.size
    storage_module.scan_cluster = MagicMock()
    storage_module.drop_text_indexes_in = MagicMock()

    clients = ModuleType('database.mongo_clients')
    clients.mongo_client = MagicMock()

    utils = ModuleType('utils')
    utils.temp = SimpleNamespace()

    import database as package
    names = ('info', 'database.migrate', 'database.storage', 'database.mongo_clients',
             'utils', 'plugins.deletext')
    saved = {name: sys.modules.get(name) for name in names}
    attrs = {name: getattr(package, name, None) for name in
             ('migrate', 'storage', 'mongo_clients')}
    sys.modules['info'] = info
    sys.modules['database.migrate'] = database_migrate
    sys.modules['database.storage'] = storage_module
    sys.modules['database.mongo_clients'] = clients
    sys.modules['utils'] = utils
    package.migrate, package.storage, package.mongo_clients = (
        database_migrate, storage_module, clients)
    try:
        sys.modules.pop('plugins.deletext', None)
        return importlib.import_module('plugins.deletext')
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        for name, value in attrs.items():
            if value is None:
                try:
                    delattr(package, name)
                except AttributeError:
                    pass
            else:
                setattr(package, name, value)


class PanelTest(IsolatedAsyncioTestCase):
    def rows(self):
        return [
            {'name': 'Cluster0', 'error': '', 'collections': 1, 'freed': 190_000_000,
             'text': [{'collection': 'mn_files', 'index': 'file_name_text',
                       'bytes': 190_000_000}]},
            {'name': 'Cluster1', 'error': '', 'collections': 1, 'freed': 0, 'text': []},
            {'name': 'Cluster2', 'error': 'did not answer in 8s', 'collections': 0,
             'freed': 0, 'text': []},
        ]

    def test_the_panel_lists_every_database(self):
        plugin = load_plugin()
        text = plugin._summary(self.rows(), 'mongodb+srv://u:p@cluster0.abc.mongodb.net')
        self.assertIn('Cluster0', text)
        self.assertIn('no text index', text)
        self.assertIn('did not answer', text)
        self.assertIn('190 MB', text)
        self.assertIn('1 text index(es)', text)

    def test_one_button_deletes_them(self):
        plugin = load_plugin()
        markup = plugin._keyboard(self.rows())
        self.assertEqual(markup.inline_keyboard[0][0].callback_data, 'deltext:drop')

    def test_no_button_when_there_is_nothing_to_delete(self):
        plugin = load_plugin()
        self.assertIsNone(plugin._keyboard([{'name': 'Cluster1', 'error': '',
                                             'text': [], 'freed': 0}]))
