"""The /migrate panel only offers buttons that can do something, and stays honest."""

import asyncio
import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock

PANEL = 'plugins.migrate'


def _load(rows, entries):
    """Import the plugin against stubbed database modules."""
    info = ModuleType('info')
    info.ADMINS = [7]
    info.COLLECTION_NAME = 'mn_files'
    info.DATABASE_NAME = 'Cluster0'

    catalog = ModuleType('database.ia_filterdb')
    catalog.mongo_collections = lambda: tuple(MagicMock(name=f'env{i}') for i in range(3))
    catalog.staging_collections = lambda: tuple(MagicMock(name=f'new{i}') for i in range(2))
    catalog.staging_entries = lambda: entries
    catalog.add_shard = MagicMock(return_value=MagicMock())
    catalog.remove_shard = MagicMock()
    catalog.index_new_shard = AsyncMock()
    catalog.invalidate_search_cache = MagicMock()

    migrate = ModuleType('database.migrate')
    migrate.CAP_BYTES = 536870912
    migrate.plan = AsyncMock(return_value=rows)
    migrate.fill_steps = MagicMock(return_value={'steps': [], 'copied': 0,
                                                 'left_over': 0, 'targets': []})
    migrate.looks_copied = lambda files, total, share=0.20: bool(total) and files >= share * total
    migrate.move = AsyncMock(return_value={'moved': 0, 'duplicates': 0,
                                           'stopped': False, 'last_id': None})
    migrate.parse_uris = MagicMock(return_value=[])
    migrate.mask_uri = lambda uri: uri
    migrate.render = lambda rows, cap=0, serving=None: 'MEDIA'

    state_copy = ModuleType('database.state_copy')
    state_copy.copy_database = AsyncMock(return_value={})

    utils = ModuleType('utils')
    utils.temp = SimpleNamespace()

    users = ModuleType('database.users_chats_db')
    users.db = SimpleNamespace(use_mongo=True, db=MagicMock())

    names = ('info', 'database.ia_filterdb', 'database.migrate',
             'database.state_copy', 'database.users_chats_db', 'utils')
    import database as package
    saved_modules = {name: sys.modules.get(name) for name in names}
    # `from database import migrate` reads the package attribute, not sys.modules
    saved_attrs = {name.split('.')[1]: getattr(package, name.split('.')[1], None)
                   for name in names if name.startswith('database.')}
    for name, module in (('migrate', migrate), ('state_copy', state_copy),
                         ('users_chats_db', users), ('ia_filterdb', catalog)):
        setattr(package, name, module)
    sys.modules['info'] = info
    sys.modules['database.ia_filterdb'] = catalog
    sys.modules['database.migrate'] = migrate
    sys.modules['database.state_copy'] = state_copy
    sys.modules['database.users_chats_db'] = users
    sys.modules['utils'] = utils
    try:
        sys.modules.pop(PANEL, None)
        plugin = importlib.import_module(PANEL)
    finally:
        for name, previous in saved_attrs.items():
            if previous is None:
                delattr(package, name)
            else:
                setattr(package, name, previous)
        for name, previous in saved_modules.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous
    return plugin, users, catalog


def row(label, files, used=0, free=1000, error='', fatal=False):
    return {'label': label, 'files': files, 'used': used, 'free': free,
            'error': error, 'fatal': fatal, 'copied': False, 'bot_data': False}


KEYS = lambda markup: [button.text for line in (markup.inline_keyboard if markup else [])  # noqa: E731
                       for button in line]


class KeyboardTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.rows = [row(1, 500), row(2, 500), row(3, 500), row(4, 0), row(5, 0)]
        self.entries = [{'uri': 'mongodb://a', 'db_name': 'c', 'files': False,
                         'bot_data': False},
                        {'uri': 'mongodb://b', 'db_name': 'c', 'files': False,
                         'bot_data': False}]

    async def load(self):
        plugin, users, catalog = _load(self.rows, self.entries)
        plugin._job.update(running=False, stop=None, text='', total=0, done=0,
                           finished=False, position={}, pointer=0)
        rows, staging = await plugin._gather()
        return plugin, rows, staging

    async def test_nothing_to_copy_shows_only_remove(self):
        plugin, rows, staging = await self.load()
        keys = KEYS(plugin._keyboard(staging))
        self.assertIn('📥 Copy all files', keys)
        self.assertNotIn('📦 Use #4', keys)

    async def test_a_copied_target_offers_the_bot_data_and_loses_the_copy_button(self):
        self.entries[0]['files'] = True
        self.entries[1]['files'] = True
        self.rows = [row(1, 500), row(2, 500), row(3, 500), row(4, 400), row(5, 300)]
        plugin, rows, staging = await self.load()
        keys = KEYS(plugin._keyboard(staging))
        self.assertNotIn('📥 Copy all files', keys)
        self.assertEqual(keys, ['📦 Use #4', '📦 Use #5'])

    async def test_an_emptied_target_is_a_target_again(self):
        self.entries[0]['files'] = True
        self.entries[1]['files'] = True
        self.rows = [row(1, 500), row(2, 500), row(3, 500), row(4, 400), row(5, 1)]
        plugin, rows, staging = await self.load()
        self.assertFalse(staging[1]['copied'])
        self.assertIn('📥 Copy all files', KEYS(plugin._keyboard(staging)))
        # the cleared mark lives in the in-memory entry
        self.assertFalse(self.entries[1]['files'])

    async def test_a_running_copy_offers_progress_and_stop(self):
        plugin, rows, staging = await self.load()
        plugin._job.update(running=True, stop=asyncio.Event())
        self.assertEqual(KEYS(plugin._keyboard(staging)), ['📊 Progress', '🛑 Stop'])

    async def test_a_saved_position_offers_continue_and_forget(self):
        plugin, rows, staging = await self.load()
        plugin._job.update(total=2_600_000, done=500_000, running=False)
        keys = KEYS(plugin._keyboard(staging))
        self.assertIn('▶️ Continue (500,000 of 2,600,000)', keys)
        self.assertIn('🗑 Forget the saved position', keys)

    async def test_the_used_database_is_named_in_the_text(self):
        self.entries[0].update(files=True, bot_data=True)
        self.entries[1]['files'] = True
        self.rows = [row(1, 500), row(2, 500), row(3, 500), row(4, 400), row(5, 300)]
        plugin, rows, staging = await self.load()
        text, _staging = await plugin._screen()
        self.assertIn('The bot\'s data is on #4', text)
