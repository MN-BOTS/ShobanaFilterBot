"""Search profiling must be invisible to normal users and cheap for admins."""

import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import textwrap
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

import search_profile


DB_PATH = Path(__file__).resolve().parents[1] / 'database' / 'ia_filterdb.py'


def load_catalog(*, mongo=True, store=None):
    settings = ModuleType('info')
    settings.DATABASE_URI = 'mongodb://127.0.0.1/?connect=false' if mongo else ''
    settings.DATABASE_NAME = 'catalog'
    settings.COLLECTION_NAME = 'files'
    settings.USE_CAPTION_FILTER = False
    settings.MONGO_INDEXED_SEARCH = False
    settings.MONGO_SEARCH_INDEX = "media_titles"
    settings.SEARCH_CACHE_TTL = 60
    settings.EMPTY_SEARCH_TTL = 300
    settings.MONGO_TEXT_SEARCH = False
    settings.MONGO_TEXT_INDEX = 'file_name_text'
    settings.MONGO_FILE_NAME_INDEX = False
    for shard in range(2, 6):
        setattr(settings, f'DATABASE_URI{shard}', '')
        setattr(settings, f'DATABASE_NAME{shard}', 'catalog')
    sql = ModuleType('database.sql_store')
    sql.store = store
    spec = importlib.util.spec_from_file_location('_test_search_profile', DB_PATH)
    catalog = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'info': settings, 'database.sql_store': sql}):
        spec.loader.exec_module(catalog)
    return catalog


def user(user_id):
    return SimpleNamespace(id=user_id)


class AdminGateTest(TestCase):
    def setUp(self):
        self.addCleanup(search_profile.configure, ())

    def test_only_configured_admins_are_profiled(self):
        search_profile.configure([7, 9])
        self.assertTrue(search_profile.is_admin(user(7)))
        self.assertTrue(search_profile.is_admin(user(9)))
        self.assertFalse(search_profile.is_admin(user(8)))
        self.assertFalse(search_profile.is_admin(user(None)))
        self.assertFalse(search_profile.is_admin(None))

    def test_nobody_is_profiled_before_configuration(self):
        self.assertFalse(search_profile.is_admin(user(7)))


class ProfileLogTest(TestCase):
    def setUp(self):
        self.addCleanup(search_profile.configure, ())

    def test_normal_searches_never_log(self):
        """stats is None for normal users, so the hook must stay silent."""
        with self.assertNoLogs('search_profile', level='INFO'):
            search_profile.log(user(8), 'kgf', None, search_profile.start(), 0)

    def test_admin_search_logs_the_breakdown(self):
        stats = {
            'cache': 'miss', 'backend': 'mongo', 'db_ms': 118.4,
            'filter_ms': 1.2, 'rust_ms': 0.3, 'mongo_ms': 110.5,
        }
        with self.assertLogs('search_profile', level='INFO') as captured:
            search_profile.log(user(7), 'kgf 2', stats, search_profile.start(), 10)

        line = captured.output[0]
        self.assertIn('Search profile (admin 7)', line)
        self.assertIn("q='kgf 2'", line)
        self.assertIn('results=10', line)
        for fragment in ('backend=mongo', 'cache=miss', 'db=118.4ms', 'rust=0.3ms',
                         'mongo=110.5ms', 'filter=1.2ms', 'handler='):
            self.assertIn(fragment, line)

    def test_missing_spans_default_to_zero(self):
        with self.assertLogs('search_profile', level='INFO') as captured:
            search_profile.log(user(7), 'x', {'db_ms': 1.0}, search_profile.start(), 1)
        self.assertIn('backend=unknown', captured.output[0])
        self.assertIn('rust=0.0ms', captured.output[0])


class SummaryTest(TestCase):
    def test_no_summary_for_normal_users(self):
        self.assertEqual(search_profile.summary(None), '')

    def test_summary_lists_the_active_stages(self):
        stats = {'cache': 'miss', 'backend': 'mongo', 'db_ms': 439.9,
                 'filter_ms': 0.0, 'rust_ms': 0.0, 'mongo_ms': 439.9, 'atlas_ms': 0.0}
        line = search_profile.summary(stats)

        self.assertTrue(line.startswith('⚡ Search:'))
        self.assertIn('backend mongo', line)
        self.assertIn('cache miss', line)
        self.assertIn('mongo 439.9ms', line)
        self.assertNotIn('rust', line)   # zero spans are dropped
        self.assertNotIn('handler', line)  # only when a start time is given

    def test_summary_can_include_the_handler_span(self):
        line = search_profile.summary({'db_ms': 1.0}, search_profile.start())
        self.assertIn('handler ', line)
        self.assertIn('db 1.0ms', line)

    def test_summary_shows_the_imdb_span_when_present(self):
        line = search_profile.summary({'db_ms': 434.9, 'mongo_ms': 434.7, 'imdb_ms': 276.1})
        self.assertIn('imdb 276.1ms', line)

    def test_summary_shows_the_text_index_span_when_present(self):
        line = search_profile.summary({'backend': 'text', 'db_ms': 12.4, 'text_ms': 11.9})
        self.assertIn('backend text', line)
        self.assertIn('text 11.9ms', line)

    def test_summary_names_a_cache_hit(self):
        line = search_profile.summary({'backend': 'cache', 'cache': 'hit', 'db_ms': 0.0})
        self.assertIn('backend cache', line)
        self.assertIn('cache hit', line)
        self.assertNotIn('unknown', line)

    def test_elapsed_ms_rounds(self):
        self.assertGreaterEqual(search_profile.elapsed_ms(search_profile.start()), 0.0)

class SearchStatsPlumbingTest(IsolatedAsyncioTestCase):
    async def test_cache_hit_and_duration_are_reported(self):
        catalog = load_catalog()
        catalog._load_search_results = AsyncMock(return_value=([], '', 0))

        stats = {}
        await catalog.get_search_results('kgf', stats=stats)
        self.assertEqual(stats['cache'], 'miss')
        self.assertIn('db_ms', stats)

        cached = {}
        await catalog.get_search_results('kgf', stats=cached)
        self.assertEqual(cached['cache'], 'hit')
        catalog._load_search_results.assert_awaited_once()

    async def test_without_stats_the_return_shape_is_unchanged(self):
        catalog = load_catalog()
        catalog._load_search_results = AsyncMock(return_value=([], '', 0))
        self.assertEqual(len(await catalog.get_search_results('kgf')), 3)

    async def test_rust_backend_is_recorded_when_the_worker_answers(self):
        catalog = load_catalog()
        catalog._rust_search.search = AsyncMock(return_value=([], '', 0))
        stats = {}
        await catalog.get_search_results('kgf', stats=stats)

        self.assertEqual(stats['backend'], 'rust')
        for key in ('filter_ms', 'rust_ms', 'db_ms'):
            self.assertIn(key, stats)

    async def test_mongo_backend_is_recorded_when_the_worker_is_idle(self):
        catalog = load_catalog()
        catalog._rust_search.search = AsyncMock(return_value=None)
        col = MagicMock()
        cursor = col.find.return_value
        cursor.sort.return_value = cursor
        cursor.skip.return_value = cursor
        cursor.limit.return_value = cursor
        cursor.to_list = AsyncMock(return_value=[])
        col.count_documents = AsyncMock(return_value=0)
        catalog._mongo_collections = [col]
        catalog.MONGO_SHARD_COUNT = 1

        stats = {}
        await catalog.get_search_results('kgf', stats=stats, fast=True)

        self.assertEqual(stats['backend'], 'mongo')
        self.assertIn('mongo_ms', stats)
        self.assertGreaterEqual(stats['rust_ms'], 0.0)


class AdminWiringTest(TestCase):
    def test_pm_filter_profiles_configured_admins_only(self):
        """Importing the plugin must register ADMINS with the profiler."""
        script = textwrap.dedent('''
            from types import SimpleNamespace

            import plugins.pm_filter  # noqa: F401  (registers the admin gate)
            import search_profile
            from info import ADMINS

            admin_id = next(admin for admin in ADMINS if isinstance(admin, int))
            assert search_profile.is_admin(SimpleNamespace(id=admin_id))
            assert not search_profile.is_admin(SimpleNamespace(id=admin_id + 1))
            assert not search_profile.is_admin(None)
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script],
            cwd=Path(__file__).resolve().parents[1],
            env={
                **{key: os.environ[key] for key in ('PATH', 'SYSTEMROOT') if key in os.environ},
                'PYTHONDONTWRITEBYTECODE': '1',
                'API_ID': '12345',
                'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
