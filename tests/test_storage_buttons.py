"""The `/storage` buttons must always answer the tap and say what happened."""

import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch


def _load(module_name, storage_module):
    """Import a plugin against stubbed info/ia_filterdb so no bot is needed."""
    info = ModuleType('info')
    info.ADMINS = [7]
    info.USE_CAPTION_FILTER = False
    info.CUSTOM_FILE_CAPTION = '{file_name}'
    catalog = ModuleType('database.ia_filterdb')
    for name in ('storage_report', 'storage_drop_unused_index', 'storage_strip_captions'):
        setattr(catalog, name, AsyncMock(return_value=[]))
    catalog.storage_drop_unused_index = AsyncMock(
        return_value={'freed': 80_000_000, 'dropped': ['files'], 'errors': []}
    )
    catalog.storage_strip_captions = AsyncMock(return_value={'documents': 5, 'errors': []})
    saved = {key: sys.modules.get(key) for key in ('info', 'database.ia_filterdb')}
    sys.modules['info'] = info
    sys.modules['database.ia_filterdb'] = catalog
    try:
        sys.modules.pop(module_name, None)
        plugin = importlib.import_module(module_name)
    finally:
        for key, value in saved.items():
            if value is None:
                sys.modules.pop(key, None)
            else:
                sys.modules[key] = value
    plugin.storage_drop_unused_index = catalog.storage_drop_unused_index
    plugin.storage_strip_captions = catalog.storage_strip_captions
    return plugin


def callback(data, *, user_id=7):
    query = MagicMock()
    query.data = data
    query.from_user = SimpleNamespace(id=user_id, username=None)
    query.answer = AsyncMock()
    query.message = MagicMock()
    query.message.reply_text = AsyncMock()
    query.message.edit_text = AsyncMock()
    return query


class StorageButtonTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.plugin = _load('plugins.storage', 'storage')

    async def test_a_stranger_gets_an_answer_but_no_action(self):
        query = callback('storage:confirm:captions', user_id=99)
        await self.plugin.storage_action(None, query)
        query.answer.assert_awaited_once()
        self.assertTrue(query.answer.await_args.kwargs.get('show_alert'))
        self.plugin.storage_strip_captions.assert_not_awaited()

    async def test_the_first_tap_explains_before_doing_anything(self):
        query = callback('storage:captions')
        await self.plugin.storage_action(None, query)
        query.message.reply_text.assert_awaited_once()
        markup = query.message.reply_text.await_args.kwargs['reply_markup']
        self.assertIn('storage:confirm:captions', str(markup))
        self.plugin.storage_strip_captions.assert_not_awaited()

    async def test_the_confirmation_runs_and_reports(self):
        query = callback('storage:confirm:captions')
        await self.plugin.storage_action(None, query)
        self.plugin.storage_strip_captions.assert_awaited_once()
        self.assertIn('Removed captions from 5 files', query.message.edit_text.await_args.args[0])

    async def test_the_index_button_runs_too(self):
        query = callback('storage:confirm:dropindex')
        await self.plugin.storage_action(None, query)
        self.plugin.storage_drop_unused_index.assert_awaited_once()
        self.assertIn('80 MB', query.message.edit_text.await_args.args[0])

    async def test_cancel_changes_nothing(self):
        query = callback('storage:confirm:cancel')
        await self.plugin.storage_action(None, query)
        query.message.edit_text.assert_awaited_once()
        self.plugin.storage_strip_captions.assert_not_awaited()

    async def test_a_failure_is_reported_on_the_button(self):
        self.plugin.storage_strip_captions.side_effect = RuntimeError('cluster full')
        query = callback('storage:confirm:captions')
        await self.plugin.storage_action(None, query)
        alerts = [call for call in query.answer.await_args_list if call.kwargs.get('show_alert')]
        self.assertTrue(alerts)
        self.assertIn('cluster full', alerts[-1].args[0])

    async def test_the_text_fallback_asks_and_then_runs(self):
        message = MagicMock()
        message.command = ['storage', 'captions', 'yes']
        message.reply_text = AsyncMock()
        await self.plugin.storage_status(None, message)
        self.plugin.storage_strip_captions.assert_awaited_once()
        self.assertIn('Removed captions', message.reply_text.await_args.args[0])

    async def test_a_plain_command_shows_only_the_report(self):
        message = MagicMock()
        message.command = ['storage']
        message.reply_text = AsyncMock()
        await self.plugin.storage_status(None, message)
        self.plugin.storage_strip_captions.assert_not_awaited()
        self.plugin.storage_drop_unused_index.assert_not_awaited()


class TextIndexButtonTest(IsolatedAsyncioTestCase):
    """A database that is about to be removed can give its text index back."""

    async def asyncSetUp(self):
        self.plugin = _load('plugins.storage', 'storage')

    async def test_it_is_not_a_menu_button(self):
        """Dropping the index is a restart decision, not a menu tap."""
        rows = [{'label': '#1', 'name': 'mn_files', 'indexes': {'file_name_text': 190_000_000},
                 'text_index': 'file_name_text', 'data': 380_000_000, 'documents': 850_000,
                 'caption_bytes': 0, 'error': ''}]
        self.assertEqual(self.plugin.buttons(rows, captions_used=False), None)

    async def test_the_text_index_is_not_an_action_any_more(self):
        """It is dropped at startup, so neither a button nor a command offers it."""
        self.assertNotIn('textindex', self.plugin._ACTIONS)
        rows = [{'label': '#1', 'name': 'mn_files', 'indexes': {'file_name_text': 190_000_000},
                 'text_index': 'file_name_text', 'data': 380_000_000, 'documents': 850_000,
                 'caption_bytes': 0, 'error': ''}]
        self.assertIsNone(self.plugin.buttons(rows, captions_used=False))
