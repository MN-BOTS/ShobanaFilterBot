import asyncio
from contextlib import contextmanager
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch


DB_PATH = Path(__file__).resolve().parents[1] / 'database' / 'global_filters.py'


def load_filters(*, collection=None, store=None):
    settings = ModuleType('info')
    settings.DATABASE_NAME = 'app'
    settings.DATABASE_URI = 'mongodb://test' if collection is not None else ''
    sql = ModuleType('database.sql_store')
    sql.store = store
    spec = importlib.util.spec_from_file_location('_test_global_filters', DB_PATH)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'info': settings, 'database.sql_store': sql}), \
         patch('database.mongo_clients.mongo_client', return_value={'app': {'global_filters': collection}}):
        spec.loader.exec_module(module)
    return module


class GlobalFiltersTest(IsolatedAsyncioTestCase):
    async def test_mongo_cache_coalesces_reads_and_invalidates_on_writes(self):
        data = {
            'movie': {'reply': 'General', 'buttons': [], 'file': None, 'alerts': []},
            'movie night': {'reply': 'Specific', 'buttons': [], 'file': None, 'alerts': []},
        }

        async def find():
            for key, rule in data.items():
                yield {'_id': key, **rule}

        async def update_one(query, update, upsert):
            self.assertTrue(upsert)
            data[query['_id']] = update['$set']

        async def delete_one(query):
            return SimpleNamespace(deleted_count=int(data.pop(query['_id'], None) is not None))

        collection = SimpleNamespace(find=MagicMock(side_effect=find), update_one=update_one, delete_one=delete_one)
        db = load_filters(collection=collection)
        first, second = await asyncio.gather(db.get_global_filters(), db.get_global_filters())
        self.assertIs(first, second)
        self.assertEqual(collection.find.call_count, 1)
        rules, patterns = first
        self.assertEqual(rules['movie night'][0], 'Specific')
        self.assertEqual(next(key for rx, key in patterns if rx.search('A Movie Night!')), 'movie night')
        self.assertFalse(any(rx.search('movietime') for rx, _ in patterns))
        await db.save_global_filter('movie', 'Updated', [], None, [])
        self.assertEqual((await db.get_global_filters())[0]['movie'][0], 'Updated')
        self.assertTrue(await db.delete_global_filter('movie'))
        self.assertNotIn('movie', (await db.get_global_filters())[0])
        self.assertEqual(collection.find.call_count, 3)

    async def test_postgres_uses_reserved_scope_and_round_trips_buttons(self):
        conn = MagicMock()
        result = conn.execute.return_value
        result.rowcount = 1
        rows = [[{'text': 'Open', 'url': 'https://example.org'}]]

        @contextmanager
        def begin():
            yield conn

        db = load_filters(store=SimpleNamespace(begin=begin))
        await db.save_global_filter('test', 'Hello', rows, None, [])
        statement, params = conn.execute.call_args.args
        self.assertIn('VALUES (0,', str(statement))
        self.assertIn('ON CONFLICT (group_id, text_key)', str(statement))
        result.all.return_value = [('test', 'Hello', params['btn'], None, params['alerts'])]
        self.assertEqual((await db.get_global_filters())[0]['test'], ('Hello', rows, None, []))
        self.assertTrue(await db.delete_global_filter('test'))
        self.assertIn('WHERE group_id=0 AND text_key=:key', str(conn.execute.call_args.args[0]))
