"""The short-lived DB caches must actually save reads and invalidate on writes.

These tests load the modules directly with stubbed dependencies so they run
without Mongo, PostgreSQL, or Pyrogram installed.
"""

import asyncio
import importlib.util
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class _Result:
    def __init__(self, rows=None, scalar=None, rowcount=0):
        self._rows = rows or []
        self._scalar = scalar
        self.rowcount = rowcount

    def first(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return self._rows

    def scalar(self):
        return self._scalar


class _Store:
    """Stand-in for ``database.sql_store.store`` that routes SQL to callers."""

    def __init__(self):
        self.router = lambda sql, params=None: _Result()

    @contextmanager
    def begin(self, *args, **kwargs):
        router = self.router

        class Conn:
            def execute(self, stmt, params=None):
                return router(str(stmt), params)

        yield Conn()

    @staticmethod
    def to_json(value):
        return json.dumps(value)

    @staticmethod
    def from_json(value, default):
        return json.loads(value) if value else default


def _info(**overrides):
    base = dict(
        DATABASE_NAME='test', DATABASE_URI='',
        DATABASE_URI2='', DATABASE_URI3='', DATABASE_URI4='', DATABASE_URI5='',
        DATABASE_NAME2='test', DATABASE_NAME3='test', DATABASE_NAME4='test', DATABASE_NAME5='test',
        IMDB=False, IMDB_TEMPLATE='', MELCOW_NEW_USERS=True, P_TTI_SHOW_OFF=False,
        PROTECT_CONTENT=False, SINGLE_BUTTON=True, SPELL_CHECK_REPLY=True,
        RANDOM_FSUB=False, REQUEST_FSUB_MODE=False,
        LONG_IMDB_DESCRIPTION=False, MAX_LIST_ELM=None,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def _load(test_case, name, relative_path, stubs):
    """Load a module file with ``stubs`` patched into ``sys.modules``."""
    stubs = dict(stubs)
    stubs.setdefault('sqlalchemy', SimpleNamespace(text=lambda sql: sql))
    spec = importlib.util.spec_from_file_location(name, ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    saved = {key: sys.modules.get(key) for key in stubs}
    sys.modules.update(stubs)
    test_case.addCleanup(lambda: _restore(saved))
    spec.loader.exec_module(module)
    return module


def _restore(saved):
    for key, value in saved.items():
        if value is None:
            sys.modules.pop(key, None)
        else:
            sys.modules[key] = value


class _Msg:
    async def reply_text(self, *args, **kwargs):
        return None

    async def edit_text(self, text):
        return None


class FilterCacheTest(IsolatedAsyncioTestCase):
    def _module(self):
        store = _Store()
        module = _load(self, '_test_filters_cache', Path('database') / 'filters_mdb.py', {
            'info': _info(),
            'database.mongo_clients': SimpleNamespace(mongo_client=lambda uri: None),
            'database.sql_store': SimpleNamespace(store=store),
            'pyrogram': SimpleNamespace(enums=SimpleNamespace(ParseMode=SimpleNamespace(MARKDOWN='md'))),
        })
        return module, store

    async def test_repeated_reads_hit_cache_until_a_write_invalidates(self):
        module, _ = self._module()
        reads = []

        def load(group_id):
            reads.append(group_id)
            return ['movie', 'series']

        with patch.object(module, '_sql_get_filters', load):
            self.assertEqual(await module.get_filters(123), ['movie', 'series'])
            self.assertEqual(await module.get_filters(123), ['movie', 'series'])
            self.assertEqual(reads, [123])

            # A different group must not share the cached list.
            await module.get_filters(456)
            self.assertEqual(reads, [123, 456])

        await module.add_filter(123, 'new', 'r', '[]', 'None', '[]')
        with patch.object(module, '_sql_get_filters', load):
            await module.get_filters(123)
            self.assertEqual(reads, [123, 456, 123])

        await module.delete_filter(_Msg(), 'new', 123)
        with patch.object(module, '_sql_get_filters', load):
            await module.get_filters(123)
            self.assertEqual(reads, [123, 456, 123, 123])

    async def test_expired_entry_is_reread(self):
        module, _ = self._module()
        with patch.object(module, '_sql_get_filters', lambda group_id: ['movie']):
            self.assertEqual(await module.get_filters(7), ['movie'])
        expiry, keywords = module._FILTERS_CACHE[7]
        module._FILTERS_CACHE[7] = (time.monotonic() - 1, keywords)
        with patch.object(module, '_sql_get_filters', lambda group_id: ['series']):
            self.assertEqual(await module.get_filters(7), ['series'])

    async def test_del_all_is_module_level_and_invalidates(self):
        module, store = self._module()
        store.router = lambda sql, params=None: (
            _Result(scalar=1) if 'COUNT(*)' in sql else _Result())
        reads = []

        def load(group_id):
            reads.append(group_id)
            return ['movie']

        with patch.object(module, '_sql_get_filters', load):
            self.assertEqual(await module.get_filters(5), ['movie'])
            self.assertEqual(reads, [5])

        self.assertTrue(asyncio.iscoroutinefunction(module.del_all))
        await module.del_all(_Msg(), 5, 'Group')

        with patch.object(module, '_sql_get_filters', load):
            self.assertEqual(await module.get_filters(5), ['movie'])
        self.assertEqual(reads, [5, 5], 'del_all must invalidate the group entry')


class UserCacheTest(IsolatedAsyncioTestCase):
    def _db(self):
        store = _Store()
        module = _load(self, '_test_users_cache', Path('database') / 'users_chats_db.py', {
            'info': _info(),
            'database.mongo_clients': SimpleNamespace(mongo_client=lambda uri: None),
            'database.sql_store': SimpleNamespace(store=store),
        })
        db = object.__new__(module.Database)
        db.use_mongo = False
        db._user_exists_cache = {}
        return module, store, db

    async def test_is_user_exist_is_cached_and_seeded_by_add_user(self):
        module, store, db = self._db()
        reads = []

        def router(sql, params=None):
            if 'SELECT 1 FROM users WHERE id=' in sql:
                reads.append(params['id'])
                return _Result(rows=[(1,)])
            return _Result()

        store.router = router
        self.assertTrue(await db.is_user_exist(7))
        self.assertTrue(await db.is_user_exist(7))
        self.assertEqual(reads, [7])

        db._user_exists_cache.clear()
        reads.clear()
        await db.add_user(99, 'Nine')
        after_add = len(reads)
        self.assertTrue(await db.is_user_exist(99))
        self.assertEqual(len(reads), after_add, 'add_user must seed the exists cache')

        await db.delete_user(99)
        self.assertIsNone(db._user_exists_cache.get(99))
        self.assertTrue(await db.is_user_exist(99))
        self.assertEqual(len(reads), after_add + 1, 'delete_user must invalidate')


class PosterCacheTest(IsolatedAsyncioTestCase):
    """Repeated IMDb lookups for a title should only hit IMDb once."""

    def _utils(self):
        pyrogram = SimpleNamespace(
            enums=SimpleNamespace(ChatMemberStatus=SimpleNamespace(
                MEMBER='member', ADMINISTRATOR='admin', OWNER='owner')),
            errors=SimpleNamespace(
                InputUserDeactivated=type('E', (Exception,), {}),
                UserNotParticipant=type('E', (Exception,), {}),
                FloodWait=type('E', (Exception,), {}),
                UserIsBlocked=type('E', (Exception,), {}),
                PeerIdInvalid=type('E', (Exception,), {}),
            ),
            types=SimpleNamespace(Message=object, InlineKeyboardButton=object, InlineKeyboardMarkup=object),
        )
        store = _Store()
        stubs = {
            'info': _info(),
            'pyrogram': pyrogram,
            'pyrogram.enums': pyrogram.enums,
            'pyrogram.errors': pyrogram.errors,
            'pyrogram.types': pyrogram.types,
            'bs4': SimpleNamespace(BeautifulSoup=object),
            'requests': SimpleNamespace(get=lambda *a, **k: None),
            'imdb_client': SimpleNamespace(
                best_match=lambda movies, title, year: movies[0],
                search_titles=lambda *a, **k: None,
                title_details=lambda *a, **k: None,
            ),
            'database.mongo_clients': SimpleNamespace(mongo_client=lambda uri: None),
            'database.sql_store': SimpleNamespace(store=store),
        }
        users = _load(self, '_test_users_poster', Path('database') / 'users_chats_db.py', stubs)
        sys.modules['database.users_chats_db'] = users
        db = object.__new__(users.Database)
        db.use_mongo = False
        db._user_exists_cache = {}
        users.store = store
        return _load(self, '_test_utils_poster', Path('utils.py'), stubs)

    async def test_successful_lookup_is_cached_and_copied(self):
        utils = self._utils()
        calls = {'search': 0, 'details': 0}

        def search(query, page=1):
            calls['search'] += 1
            return {'results': [{'imdbID': 'tt1375666', 'Year': '2010', 'Type': 'movie'}]}

        def details(movie_id):
            calls['details'] += 1
            return {
                'Title': 'Inception', 'Year': '2010', 'imdbID': movie_id,
                'Poster': 'https://example.invalid/poster.jpg', 'imdbRating': '8.8',
            }

        utils.search_titles = search
        utils.title_details = details

        first = await utils.get_poster('Inception 2010')
        second = await utils.get_poster('  inception 2010 ')
        self.assertEqual(first['title'], 'Inception')
        self.assertEqual(second['title'], 'Inception')
        self.assertEqual(calls, {'search': 1, 'details': 1})

        # Callers must not be able to poison the cached entry.
        first['title'] = 'Mutated'
        third = await utils.get_poster('Inception 2010')
        self.assertEqual(third['title'], 'Inception')
        self.assertEqual(calls, {'search': 1, 'details': 1})

    async def test_failed_lookup_is_not_cached(self):
        utils = self._utils()
        calls = {'search': 0}

        def search(query, page=1):
            calls['search'] += 1
            if calls['search'] == 1:
                raise RuntimeError('imdb unavailable')
            return {'results': [{'imdbID': 'tt1375666', 'Year': '2010', 'Type': 'movie'}]}

        utils.search_titles = search
        utils.title_details = lambda movie_id: {'Title': 'Inception', 'Year': '2010', 'imdbID': movie_id}
        utils.best_match = lambda movies, title, year: movies[0]

        self.assertIsNone(await utils.get_poster('Inception 2010'))
        result = await utils.get_poster('Inception 2010')
        self.assertEqual(result['title'], 'Inception')
        self.assertEqual(calls['search'], 2)
