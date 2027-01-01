"""The text-index path is additive: it may only answer, never change results."""

import asyncio
import importlib.util
import re
from pathlib import Path
import sys
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from pymongo.errors import OperationFailure

from database.text_search import TextCatalogSearch, text_query


NAME = {'file_name': re.compile(r'(\b|[.: ])kgf(\b|[.: ])', re.IGNORECASE)}


ROOT = Path(__file__).resolve().parents[1]


def shard(rows, *, indexes=None, count=None, error=None):
    col = MagicMock()
    cursor = col.find.return_value
    cursor.sort.return_value = cursor
    cursor.skip.return_value = cursor
    cursor.limit.return_value = cursor
    cursor.to_list = AsyncMock(return_value=rows)
    col.count_documents = AsyncMock(return_value=len(rows) if count is None else count)
    col.index_information = AsyncMock(
        return_value={'file_name_text' if indexes is None else indexes:
                      {'key': [('file_name', 'text'), ('_fts', 'text'), ('_ftsx', 1)]}}
    )
    if error is not None:
        cursor.to_list = AsyncMock(side_effect=error)
    return col


def doc(name, created_at):
    return {'_id': name, 'file_name': name, 'created_at': created_at}


class TextQueryTest(IsolatedAsyncioTestCase):
    def test_operators_in_user_input_are_removed(self):
        # $text understands -negation, "phrases" and backslash escapes.
        self.assertEqual(text_query('-Kgf "Chapter" \\2'), 'Kgf Chapter 2')

    def test_punctuation_only_query_is_not_searchable(self):
        self.assertEqual(text_query('  ... ---  '), '')

    def test_empty_query(self):
        self.assertEqual(text_query(None), '')


class TextCatalogSearchTest(IsolatedAsyncioTestCase):
    async def test_single_shard_page_in_fast_mode(self):
        rows = [doc('KGF Chapter 2', 3), doc('KGF Chapter 1', 2), doc('KGF', 1)]
        col = shard(rows)
        found = await TextCatalogSearch([col]).search('kgf', None, 0, 2, True, name_filter=NAME)
        self.assertIsNotNone(found)
        docs, next_offset, total = found
        self.assertEqual([d['file_name'] for d in docs], ['KGF Chapter 2', 'KGF Chapter 1'])
        self.assertEqual(next_offset, 2)
        self.assertEqual(total, 3)  # page + one for "there is more"
        col.find.assert_called_once()
        sent = col.find.call_args.args[0]
        self.assertEqual(sent['$text'], {'$search': 'kgf'})
        self.assertIs(sent['file_name'], NAME['file_name'])  # regex still decides

    async def test_no_more_pages(self):
        col = shard([doc('KGF', 1)])
        docs, next_offset, total = await TextCatalogSearch([col]).search('kgf', None, 0, 10, True, name_filter=NAME)
        self.assertEqual(len(docs), 1)
        self.assertEqual(next_offset, '')
        self.assertEqual(total, 1)

    async def test_multi_shard_merges_newest_first(self):
        first = shard([doc('KGF a', 4), doc('KGF c', 2)])
        second = shard([doc('KGF b', 3), doc('KGF d', 1)])
        docs, next_offset, total = await TextCatalogSearch([first, second]).search('kgf', None, 0, 2, True, name_filter=NAME)
        self.assertEqual([d['file_name'] for d in docs], ['KGF a', 'KGF b'])
        self.assertEqual(next_offset, 2)

    async def test_exact_count_without_fast(self):
        col = shard([doc('KGF', 1)], count=1)
        docs, next_offset, total = await TextCatalogSearch([col]).search('kgf', None, 0, 10, False, name_filter=NAME)
        self.assertEqual(total, 1)
        self.assertEqual(next_offset, '')

    async def test_no_match_falls_back_to_the_caller(self):
        """An empty page must not be answered here: regex also finds partial words."""
        self.assertIsNone(await TextCatalogSearch([shard([])]).search('kgf', None, 0, 10, True, name_filter=NAME))

    async def test_missing_index_falls_back(self):
        col = shard([doc('KGF', 1)], indexes='something_else')
        col.index_information = AsyncMock(return_value={'other': {'key': [('created_at', -1)]}})
        self.assertIsNone(await TextCatalogSearch([col]).search('kgf', None, 0, 10, True, name_filter=NAME))
        col.find.assert_not_called()

    async def test_index_under_another_name_is_accepted(self):
        col = shard([doc('KGF', 1)])
        col.index_information = AsyncMock(
            return_value={'custom_name': {'key': [('file_name', 'text')]}}
        )
        found = await TextCatalogSearch([col]).search('kgf', None, 0, 10, True, name_filter=NAME)
        self.assertIsNotNone(found)

    async def test_server_error_disables_the_path_temporarily(self):
        col = shard([], error=OperationFailure('text index required'))
        search = TextCatalogSearch([col])
        self.assertIsNone(await search.search('kgf', None, 0, 10, True, name_filter=NAME))
        # Second attempt in the same window must not touch MongoDB at all.
        col.index_information.reset_mock()
        self.assertIsNone(await search.search('kgf', None, 0, 10, True, name_filter=NAME))
        col.index_information.assert_not_called()

    async def test_file_type_is_pushed_into_the_query(self):
        col = shard([doc('KGF', 1)])
        await TextCatalogSearch([col]).search('kgf', 'video', 0, 10, True, name_filter=NAME)
        sent = col.find.call_args.args[0]
        self.assertEqual(sent['file_type'], 'video')
        self.assertIn('file_name', sent)

    async def test_several_words_narrow_on_one_word_and_keep_the_regex(self):
        """$text ORs its terms, so only the most distinctive one is sent."""
        col = shard([doc('Salt N Pepper 2011', 1)])
        found = await TextCatalogSearch([col]).search(
            'salt n pepper 2011', None, 0, 10, True, name_filter=NAME,
        )
        self.assertIsNotNone(found)
        sent = col.find.call_args.args[0]
        self.assertEqual(sent['$text'], {'$search': 'pepper'})
        self.assertIn('file_name', sent)  # the caller's regex still decides

    async def test_a_year_never_wins_over_a_title_word(self):
        col = shard([doc('KGF Chapter 2 2018', 1)])
        await TextCatalogSearch([col]).search('Kgf 2018', None, 0, 10, True, name_filter=NAME)
        self.assertEqual(col.find.call_args.args[0]['$text'], {'$search': 'Kgf'})

    async def test_codec_and_language_tags_do_not_win_either(self):
        col = shard([doc('Innale 2019 Malayalam 1080p', 1)])
        await TextCatalogSearch([col]).search(
            'Innale 2019 Malayalam 1080p', None, 0, 10, True, name_filter=NAME,
        )
        self.assertEqual(col.find.call_args.args[0]['$text'], {'$search': 'Innale'})

    async def test_an_unindexed_word_falls_back_instead_of_answering_empty(self):
        col = shard([])  # the index holds nothing for that word
        self.assertIsNone(await TextCatalogSearch([col]).search(
            'salt n pepper 2011', None, 0, 10, True, name_filter=NAME,
        ))

    async def test_a_missing_regex_filter_is_refused(self):
        """Without the caller's regex the index could answer with unrelated titles."""
        col = shard([doc('KGF', 1)])
        self.assertIsNone(await TextCatalogSearch([col]).search('kgf', None, 0, 10, True))

    async def test_out_of_range_requests_are_left_to_the_caller(self):
        col = shard([doc('KGF', 1)])
        search = TextCatalogSearch([col])
        self.assertIsNone(await search.search('kgf', None, 9000, 10, True, name_filter=NAME))
        self.assertIsNone(await search.search('kgf', None, 0, 0, True, name_filter=NAME))
        col.find.assert_not_called()


def load_catalog():
    settings = MagicMock()
    settings.DATABASE_URI = 'mongodb://127.0.0.1/?connect=false'
    settings.DATABASE_NAME = 'catalog'
    settings.COLLECTION_NAME = 'files'
    settings.USE_CAPTION_FILTER = False
    settings.MONGO_INDEXED_SEARCH = False
    settings.MONGO_SEARCH_INDEX = 'media_titles'
    settings.SEARCH_CACHE_TTL = 60
    settings.EMPTY_SEARCH_TTL = 300
    settings.MONGO_TEXT_SEARCH = True
    settings.MONGO_TEXT_INDEX = 'file_name_text'
    settings.MONGO_FILE_NAME_INDEX = False
    settings.MONGO_SHARD_COUNT = 1
    for name in ('DATABASE_URI2', 'DATABASE_URI3', 'DATABASE_URI4', 'DATABASE_URI5'):
        setattr(settings, name, '')
    for name in ('DATABASE_NAME2', 'DATABASE_NAME3', 'DATABASE_NAME4', 'DATABASE_NAME5'):
        setattr(settings, name, 'catalog')
    sql = MagicMock()
    sql.store = None
    spec = importlib.util.spec_from_file_location('_test_text_backend', ROOT / 'database' / 'ia_filterdb.py')
    catalog = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'info': settings, 'database.sql_store': sql,
                                  'database.mongo_clients': MagicMock()}):
        spec.loader.exec_module(catalog)
    catalog._mongo_collections = MagicMock()
    return catalog


async def drain(catalog):
    for _ in range(10):
        pending = list(catalog._BACKGROUND_TASKS)
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


class TextIndexBuildTest(IsolatedAsyncioTestCase):
    """Startup must schedule the build, not wait for it."""

    def collection(self, error=None):
        col = MagicMock()
        col.name = 'files'
        col.create_index = AsyncMock(side_effect=error)
        return col

    async def test_build_is_scheduled_and_named(self):
        catalog = load_catalog()
        col = self.collection()
        catalog._mongo_collections = [col]
        catalog.Media.start_text_index_build()
        await drain(catalog)
        col.create_index.assert_awaited_once_with(
            [('file_name', 'text')], name='file_name_text'
        )

    async def test_failed_build_is_only_logged(self):
        catalog = load_catalog()
        col = self.collection(error=OperationFailure('already exists'))
        catalog._mongo_collections = [col]
        catalog.Media.start_text_index_build()
        await drain(catalog)  # would raise here if the task leaked an exception
        self.assertEqual(catalog._BACKGROUND_TASKS, set())


class CatalogBackendLabelTest(IsolatedAsyncioTestCase):
    """The admin profile must name the path that actually answered."""

    load = staticmethod(load_catalog)

    async def test_cache_hit_names_the_cache_not_unknown(self):
        catalog = self.load()
        async def loader(*args, **kwargs):
            stats['backend'] = 'mongo'
            return [], '', 0

        stats = {}
        with patch.object(catalog, '_load_search_results', loader):
            await catalog.get_search_results('kgf', max_results=10, fast=True, stats=stats)
        self.assertEqual(stats['cache'], 'miss')
        self.assertEqual(stats['backend'], 'mongo')

        again = {}
        await catalog.get_search_results('kgf', max_results=10, fast=True, stats=again)
        self.assertEqual(again['cache'], 'hit')
        self.assertEqual(again['backend'], 'cache')
        self.assertEqual(again['db_ms'], 0.0)

    async def test_text_path_wins_and_is_reported(self):
        catalog = self.load()
        catalog._text_search = MagicMock()
        catalog._text_search.search = AsyncMock(return_value=([{'file_name': 'KGF'}], 10, 42))
        stats = {}
        result = await catalog.get_search_results('kgf', max_results=10, fast=True, stats=stats)
        self.assertEqual(result[2], 42)
        self.assertEqual(stats['backend'], 'text')
        self.assertIn('text_ms', stats)


class TextSearchDefaultsTest(IsolatedAsyncioTestCase):
    """A deploy must fix rare-title latency without anyone editing env vars."""

    def test_disabled_without_any_configuration(self):
        import os
        import subprocess

        env = {k: v for k, v in os.environ.items()
               if k not in ('MONGO_TEXT_SEARCH', 'MONGO_TEXT_INDEX')}
        env.setdefault('API_ID', '12345')
        env.setdefault('API_HASH', '0123456789abcdef0123456789abcdef')
        result = subprocess.run(
            [sys.executable, '-c',
             'import info; print(info.MONGO_TEXT_SEARCH, info.MONGO_TEXT_INDEX)'],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'False file_name_text')

    def test_can_still_be_turned_on(self):
        import os
        import subprocess

        env = dict(os.environ, MONGO_TEXT_SEARCH='true')
        env.setdefault('API_ID', '12345')
        env.setdefault('API_HASH', '0123456789abcdef0123456789abcdef')
        result = subprocess.run(
            [sys.executable, '-c', 'import info; print(info.MONGO_TEXT_SEARCH)'],
            cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'True')


class VerificationCostTest(IsolatedAsyncioTestCase):
    """Every verification is a round trip per shard, on the search path."""

    async def test_a_successful_query_stops_the_rechecking(self):
        import time as time_module

        rows = [doc('Salt N Pepper 2011', 1)]
        col = shard(rows)
        search = TextCatalogSearch([col])
        await search.search('salt n pepper 2011', None, 0, 10, True, name_filter=NAME)
        self.assertEqual(col.index_information.await_count, 1)

        # A minute later the old TTL would re-verify; a proven index must not.
        later = time_module.monotonic() + 120
        with patch('database.text_search.time.monotonic', return_value=later):
            await search.search('salt n pepper 2011', None, 0, 10, True, name_filter=NAME)
        self.assertEqual(col.index_information.await_count, 1)

    async def test_a_failure_forces_a_fresh_check(self):
        import time as time_module

        col = shard([doc('KGF', 1)])
        search = TextCatalogSearch([col])
        await search.search('kgf', None, 0, 10, True, name_filter=NAME)
        self.assertEqual(col.index_information.await_count, 1)

        col.find.return_value.to_list = AsyncMock(side_effect=OperationFailure('boom'))
        later = time_module.monotonic() + 10
        with patch('database.text_search.time.monotonic', return_value=later):
            self.assertIsNone(
                await search.search('kgf', None, 0, 10, True, name_filter=NAME)
            )
        self.assertEqual(search._ready_until, 0)


class NoTextIndexTest(IsolatedAsyncioTestCase):
    """The text index is opt-in: off by default, and dropped at startup."""

    async def test_nothing_is_built_when_text_search_is_off(self):
        catalog = load_catalog()
        catalog.MONGO_TEXT_SEARCH = False
        col = MagicMock()
        col.name = 'files'
        col.create_index = AsyncMock()
        catalog._mongo_collections = [col]
        catalog.Media.start_text_index_build()
        await drain(catalog)
        self.assertEqual(col.create_index.await_count, 0)

    async def test_it_is_built_when_text_search_is_asked_for(self):
        catalog = load_catalog()
        catalog.MONGO_TEXT_SEARCH = True
        col = MagicMock()
        col.name = 'files'
        col.create_index = AsyncMock()
        col.estimated_document_count = AsyncMock(return_value=10)
        catalog._mongo_collections = [col]
        catalog.Media.start_text_index_build()
        await drain(catalog)
        self.assertEqual(col.create_index.await_count, 1)

    async def test_the_startup_drop_asks_for_the_text_index_when_it_is_off(self):
        catalog = load_catalog()
        catalog.MONGO_TEXT_SEARCH = False
        catalog._mongo_collections = [MagicMock()]
        result = {'freed': 190_000_000, 'dropped': ['file_name_text'], 'errors': []}
        with patch('database.storage.drop_unused_indexes',
                   new=AsyncMock(return_value=result)) as drop:
            await catalog.drop_unused_indexes()
        self.assertTrue(drop.await_args.kwargs['text'])