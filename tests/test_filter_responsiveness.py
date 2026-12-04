"""Manual-filter reads must not block the Telegram event loop on PostgreSQL."""

import asyncio
import importlib.util
from pathlib import Path
import threading
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch


class FilterResponsivenessTest(IsolatedAsyncioTestCase):
    async def test_postgres_filter_reads_run_off_event_loop(self):
        path = Path(__file__).resolve().parents[1] / 'database' / 'filters_mdb.py'
        spec = importlib.util.spec_from_file_location('_test_filters_responsiveness', path)
        module = importlib.util.module_from_spec(spec)
        settings = SimpleNamespace(DATABASE_NAME='test', DATABASE_URI='')
        with patch.dict('sys.modules', {'info': settings, 'database.sql_store': SimpleNamespace(store=None)}):
            spec.loader.exec_module(module)

        main_thread = threading.get_ident()
        def load(group_id):
            self.assertNotEqual(threading.get_ident(), main_thread)
            return ['movie']
        def find(group_id, name):
            self.assertNotEqual(threading.get_ident(), main_thread)
            return ('reply', '[]', '[]', 'None')
        with patch.object(module, '_sql_get_filters', load), patch.object(module, '_sql_find_filter', find):
            keys, rule = await asyncio.gather(module.get_filters(123), module.find_filter(123, 'movie'))
        self.assertEqual(keys, ['movie'])
        self.assertEqual(rule, ('reply', '[]', '[]', 'None'))
