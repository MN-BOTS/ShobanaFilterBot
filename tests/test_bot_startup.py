import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class BotStartupTest(unittest.TestCase):
    def test_bot_registers_plugins_without_connecting(self):
        # Use an isolated interpreter because bot.py configures process-wide logging.
        # No production credentials or database configuration are needed for this test.
        script = textwrap.dedent('''
            from unittest.mock import patch

            import dns.resolver  # Required for mongodb+srv connection strings.
            import psycopg2     # Also ship the optional PostgreSQL driver.

            with patch("logging.config.fileConfig"):
                from bot import Bot

            bot = Bot()
            with patch.object(bot, "add_handler") as add_handler:
                bot.load_plugins()
                assert add_handler.called, "no Telegram plugins registered their handlers"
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
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_result_links_and_delivery_on_both_pages(self):
        script = textwrap.dedent('''
            import asyncio
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch

            from pyrogram import enums
            from plugins import commands, pm_filter

            async def check():
                file_id = 'BAADAgADt3oABi5qAAYWBA'
                media = NS(file_id=file_id, file_name='Example', file_size=100, caption=None)
                expected_url = f'https://t.me/example_bot?start=filep_{file_id}'
                user = NS(id=7, mention='User')
                chat = NS(id=-100123, type=enums.ChatType.SUPERGROUP)
                message = NS(id=42, chat=chat, from_user=user, text='example',
                             reply_text=AsyncMock(return_value=NS(delete=AsyncMock())))
                query = NS(data='next_7_-100123-42_10', from_user=user, message=message,
                           edit_message_reply_markup=AsyncMock(), answer=AsyncMock())
                settings = dict(button=True, file_secure=True, imdb=False, template='')
                with patch.object(pm_filter, 'HYPER_MODE', False), \\
                     patch.object(pm_filter.temp, 'U_NAME', 'example_bot'), \\
                     patch.object(pm_filter, 'get_settings', AsyncMock(return_value=settings)), \\
                     patch.object(pm_filter, 'get_search_results', AsyncMock(return_value=([media], 10, 11, 0.001))), \\
                     patch.object(pm_filter.asyncio, 'sleep', AsyncMock()):
                    await pm_filter.auto_filter(None, message)
                    rows = message.reply_text.await_args.kwargs['reply_markup'].inline_keyboard
                    assert rows[0][0].url == expected_url and rows[0][0].callback_data is None
                    assert rows[1][-1].callback_data == query.data
                    settings['button'] = False
                    await pm_filter.next_page(None, query)
                    rows = query.edit_message_reply_markup.await_args.kwargs['reply_markup'].inline_keyboard
                    assert len(rows[0]) == 2 and all(b.url == expected_url for b in rows[0])
                    assert rows[1][0].callback_data == 'next_7_-100123-42_0'
                    with patch.object(pm_filter, 'HYPER_MODE', True):
                        caption, buttons = pm_filter._file_results([media], settings, separator='--')
                        assert expected_url in caption and not buttons
                    settings['file_secure'] = False
                    _, buttons = pm_filter._file_results([media], settings, separator='--')
                    assert buttons[0][0].url == f'https://t.me/example_bot?start=file_{file_id}'

                pm_message = NS(id=44, chat=NS(id=7, type=enums.ChatType.PRIVATE),
                                from_user=user, forward_origin=None, text='example',
                                reply_text=AsyncMock(return_value=NS(delete=AsyncMock())))
                assert await pm_filter._search_message_filter(None, None, pm_message)
                for special in ['/start', 'https://t.me/example/123']:
                    assert not await pm_filter._search_message_filter(None, None, NS(
                        text=special, chat=pm_message.chat, from_user=user, forward_origin=None,
                    ))
                pm_message.forward_origin = object()
                assert not await pm_filter._search_message_filter(None, None, pm_message)
                pm_message.forward_origin = None
                with patch.object(pm_filter, 'PM_SEARCH_ENABLED', True), \\
                     patch.object(pm_filter, 'AUTH_USERS', [user.id]), \\
                     patch.object(pm_filter, 'HYPER_MODE', False), \\
                     patch.object(pm_filter.temp, 'U_NAME', 'example_bot'), \\
                     patch.dict(pm_filter._PM_SEARCH_SETTINGS, settings, clear=False), \\
                     patch.object(pm_filter, 'get_settings', AsyncMock()) as group_settings, \\
                     patch.object(pm_filter, 'get_global_filters', AsyncMock(return_value=({}, ()))), \\
                     patch.object(pm_filter, '_expire_result', AsyncMock()), \\
                     patch.object(pm_filter, 'is_subscribed', AsyncMock(side_effect=[False, True])), \\
                     patch.object(pm_filter, 'create_invite_links', AsyncMock(return_value={1: 'https://t.me/updates'})), \\
                     patch.object(pm_filter, 'get_search_results', AsyncMock(return_value=([media], 10, 11, 0.001))) as search:
                    await pm_filter.give_filter(None, pm_message)
                    rows = pm_message.reply_text.await_args.kwargs['reply_markup'].inline_keyboard
                    assert rows[0][0].url == 'https://t.me/updates'
                    search.assert_not_awaited()
                    await pm_filter.give_filter(None, pm_message)
                    rows = pm_message.reply_text.await_args.kwargs['reply_markup'].inline_keyboard
                    assert rows[0][0].url == f'https://t.me/example_bot?start=file_{file_id}'
                    assert rows[1][-1].callback_data == 'next_7_7-44_10'
                    pm_query = NS(data=rows[1][-1].callback_data, message=pm_message,
                                  from_user=user, edit_message_reply_markup=AsyncMock(), answer=AsyncMock())
                    await pm_filter.next_page(None, pm_query)
                    assert search.await_args.kwargs['offset'] == 10
                    assert pm_query.edit_message_reply_markup.await_args.kwargs['reply_markup'].inline_keyboard[0][0].url
                    assert search.await_count == 2
                    group_settings.assert_not_awaited()
                    with patch.object(pm_filter, 'AUTH_USERS', [99]):
                        await pm_filter.give_filter(None, pm_message)
                        await pm_filter.next_page(None, pm_query)
                    assert search.await_count == 2
                    with patch.object(pm_filter.temp, 'BANNED_USERS', [user.id]):
                        assert not await pm_filter._search_message_filter(None, None, pm_message)
                    with patch.object(pm_filter, 'PM_SEARCH_ENABLED', False):
                        await pm_filter.give_filter(None, pm_message)
                    assert pm_message.reply_text.await_args.kwargs['reply_markup'].inline_keyboard[0][0].url == pm_filter.PM_SEARCH_GROUP_LINK
                    assert search.await_count == 2

                # Slow expiration must not occupy dispatcher workers or delay
                # later searches, even when more than 50 are in flight.
                release = asyncio.Event()
                async def delayed_delete(result, delay):
                    await release.wait()
                    await result.delete()

                results = []
                async def send_result(*args, **kwargs):
                    result = NS(delete=AsyncMock())
                    results.append(result)
                    return result

                with patch.object(pm_filter, '_delete_later', delayed_delete), \\
                     patch.object(pm_filter, 'get_settings', AsyncMock(return_value=settings)), \\
                     patch.object(pm_filter, 'get_search_results', AsyncMock(return_value=([media], 10, 11, 0.001))), \\
                     patch.object(pm_filter.temp, 'U_NAME', 'example_bot'):
                    settings['imdb'] = False
                    for number in range(60):
                        incoming = NS(id=number + 100, chat=chat, from_user=user,
                                      text='example', reply_text=AsyncMock(side_effect=send_result))
                        await asyncio.wait_for(pm_filter.auto_filter(None, incoming), timeout=1)
                    assert len(results) == 60
                    assert all(not result.delete.await_count for result in results)
                    assert len(pm_filter._BACKGROUND_TASKS) >= 60
                    # An older expiry must not remove newer pagination state.
                    reused = incoming
                    await pm_filter.auto_filter(None, reused)
                    release.set()
                    await asyncio.gather(*tuple(pm_filter._BACKGROUND_TASKS))
                    assert all(result.delete.await_count == 1 for result in results)
                    assert f'{chat.id}-{reused.id}' not in pm_filter.BUTTONS

                # Spell suggestions remain usable while their cleanup is pending,
                # including when automatic deletion of the user's query is enabled.
                release = asyncio.Event()
                suggestion = NS(delete=AsyncMock())
                incoming = NS(id=500, chat=chat, from_user=user, text='example',
                              reply_text=AsyncMock(return_value=suggestion), delete=AsyncMock())
                with patch.object(pm_filter, '_delete_later', delayed_delete), \\
                     patch.object(pm_filter, 'DELETE_USER_SEARCH_MESSAGE', True), \\
                     patch.object(pm_filter, 'manual_filters', AsyncMock()), \\
                     patch.object(pm_filter, 'apply_global_filter', AsyncMock()), \\
                     patch.object(pm_filter, 'get_settings', AsyncMock(return_value={**settings, 'spell_check': True})), \\
                     patch.object(pm_filter, 'get_search_results', AsyncMock(return_value=([], '', 0, 0.1))), \\
                     patch.object(pm_filter, 'get_poster', AsyncMock(return_value=[{'title': 'Example'}])):
                    await asyncio.wait_for(pm_filter.give_filter(None, incoming), timeout=1)
                    spell_key = (chat.id, incoming.id)
                    assert pm_filter.SPELL_CHECK[spell_key] == ['Example']
                    incoming.delete.assert_not_awaited()
                    release.set()
                    await asyncio.gather(*tuple(pm_filter._BACKGROUND_TASKS))
                    incoming.delete.assert_awaited_once()
                    suggestion.delete.assert_awaited_once()
                    assert spell_key not in pm_filter.SPELL_CHECK

                old, new = object(), object()
                key = 'reused'
                pm_filter.BUTTONS[key] = 'new search'
                pm_filter._RESULT_TOKENS[key] = new
                with patch.object(pm_filter, '_delete_later', AsyncMock()):
                    await pm_filter._expire_result(NS(), key, old)
                    assert pm_filter.BUTTONS[key] == 'new search'
                    await pm_filter._expire_result(NS(), key, new)
                    assert key not in pm_filter.BUTTONS

                start_message = NS(chat=NS(type=enums.ChatType.PRIVATE), from_user=user,
                                   command=['start', expected_url.split('=')[1]], reply=AsyncMock())
                client = NS(send_message=AsyncMock())
                with patch.object(commands.db, 'is_user_exist', AsyncMock(return_value=True)), \\
                     patch.object(commands, 'get_file_details', AsyncMock(return_value=[media])) as lookup, \\
                     patch.object(commands, 'create_invite_links', AsyncMock(return_value={1: 'https://t.me/updates'})), \\
                     patch.object(commands, 'is_subscribed', AsyncMock(side_effect=[False, True, True])), \\
                     patch.object(commands, 'send_file_to_user', AsyncMock()) as send:
                    await commands.start(client, start_message)
                    lookup.assert_not_awaited()
                    send.assert_not_awaited()
                    retry = client.send_message.await_args.kwargs['reply_markup'].inline_keyboard[-1][0]
                    assert retry.callback_data == f'checksubp#{file_id}'
                    await commands.start(client, start_message)
                    lookup.assert_awaited_once_with(file_id)
                    send.assert_awaited_once()
                    assert send.await_args.kwargs['file_id'] == file_id
                    assert send.await_args.kwargs['protect_content_flag'] is True
                    lookup.return_value = []
                    await commands.start(client, start_message)
                    start_message.reply.assert_awaited_once_with('No such file exist.')
                    send.assert_awaited_once()

            asyncio.run(check())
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
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_global_filter_commands_and_combined_search(self):
        script = textwrap.dedent('''
            import asyncio
            import re
            import time
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch

            from pyrogram import enums
            from pyrogram.types.messages_and_media.message import Str
            from plugins import catalog_duplicates, global_filters, pm_filter

            async def check():
                chat = NS(id=-100123, type=enums.ChatType.SUPERGROUP)
                actor = NS(id=34567, username=None)
                message = NS(id=9, chat=chat, from_user=actor, sender_chat=None, outgoing=False,
                             reply_to_message=None, reply_text=AsyncMock())
                message.text = Str('/gfilter "movie night" Hello [Info](buttonalert:More info)').init([])
                assert await global_filters._MANAGE(None, message)
                actor.id = 55555  # Even a group admin not in ADMINS is not allowed.
                assert not await global_filters._MANAGE(None, message)
                actor.id = 34567
                message.sender_chat = chat
                assert not await global_filters._MANAGE(None, message)
                message.sender_chat = None
                message.chat = NS(id=actor.id, type=enums.ChatType.PRIVATE)
                with patch.object(global_filters, 'save_global_filter', AsyncMock()) as save:
                    await global_filters.add_global_filter(None, message)
                    key, reply, buttons, file_id, alerts = save.await_args.args
                    assert key == 'movie night' and reply.strip() == 'Hello'
                    assert buttons[0][0]['callback_data'] == 'galert:0:movie night'
                    assert file_id is None and alerts == ['More info']
                with patch.object(global_filters, 'delete_global_filter', AsyncMock(return_value=True)) as remove:
                    message.text = Str('/delgfilter "Movie Night"').init([])
                    await global_filters.remove_global_filter(None, message)
                    remove.assert_awaited_once_with(key)

                client = NS(send_message=AsyncMock(), send_cached_media=AsyncMock())
                message.chat = chat
                message.text = 'MOVIE NIGHT please'
                rules = {key: (reply, buttons, None, alerts)}
                patterns = ((re.compile(re.escape(key), re.I), key),)
                with patch.object(pm_filter, 'get_global_filters', AsyncMock(return_value=(rules, patterns))) as load, \\
                     patch.object(pm_filter, 'manual_filters', AsyncMock(return_value=None)) as manual, \\
                     patch.object(pm_filter, 'auto_filter', AsyncMock()) as catalog, \\
                     patch.object(pm_filter, 'is_subscribed', AsyncMock(return_value=True)):
                    await pm_filter.give_filter(client, message)
                    load.assert_awaited_once()
                    client.send_message.assert_awaited_once()
                    catalog.assert_awaited_once_with(client, message)
                    manual.return_value = False
                    await pm_filter.give_filter(client, message)
                    assert client.send_message.await_count == 2
                    assert catalog.await_count == 2
                    query = NS(data='galert:0:movie night', answer=AsyncMock())
                    await pm_filter.cb_handler(client, query)
                    query.answer.assert_awaited_once_with('More info', show_alert=True)
                    query.data = 'galert:9:movie night'
                    await pm_filter.cb_handler(client, query)
                    assert query.answer.await_args.args[0] == 'This alert is no longer available.'
                    message.chat = NS(id=actor.id, type=enums.ChatType.PRIVATE)
                    rules[key] = ('Media caption', [], 'sample-file-id', [])
                    await pm_filter.search_in_pm(client, message)
                    assert client.send_cached_media.await_args.args == (actor.id, 'sample-file-id')
                    assert manual.await_count == 2  # PM needs no group connection.
                    message.text = 'no filter here'
                    await pm_filter.search_in_pm(client, message)
                    assert catalog.await_count == 4
                    catalog.assert_awaited_with(client, message)

                # A spelling suggestion must also deliver both filter replies and catalog results.
                original = NS(id=20)
                suggestion = NS(id=21, chat=chat, reply_to_message=original)
                query = NS(data='spol#34567#0', from_user=actor, message=suggestion, answer=AsyncMock())
                pm_filter.SPELL_CHECK[(chat.id, original.id)] = ['movie night']
                with patch.object(pm_filter, 'manual_filters', AsyncMock(return_value=None)) as manual, \\
                     patch.object(pm_filter, 'apply_global_filter', AsyncMock(return_value=True)) as global_filter, \\
                     patch.object(pm_filter, 'get_search_results', AsyncMock(return_value=(['file'], 0, 1, 0.1))) as search, \\
                     patch.object(pm_filter, 'auto_filter', AsyncMock()) as catalog:
                    await pm_filter.advantage_spoll_choker(client, query)
                    manual.assert_awaited_once_with(client, suggestion, text='movie night')
                    global_filter.assert_awaited_once()
                    search.assert_awaited_once()
                    catalog.assert_awaited_once_with(client, query, ('movie night', ['file'], 0, 1, 0.1))

                pending = NS(owner=actor.id, token='test-token', expires=time.monotonic() + 60)
                confirm = NS(data='dedup:apply:test-token', from_user=NS(id=55555, username=None),
                             message=message, answer=AsyncMock())
                with patch.object(catalog_duplicates, '_pending', pending), \\
                     patch.object(catalog_duplicates, '_job', catalog_duplicates.CleanupJob(actor.id, 'test-token', started=time.monotonic())), \\
                     patch.object(catalog_duplicates, '_apply', AsyncMock()) as apply:
                    await pm_filter.cb_handler(client, confirm)
                    apply.assert_not_called()
                    confirm.from_user = actor
                    await pm_filter.cb_handler(client, confirm)
                    await catalog_duplicates._task
                    apply.assert_awaited_once_with(message, pending)
                    await pm_filter.cb_handler(client, confirm)
                    apply.assert_awaited_once()

            asyncio.run(check())
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script],
            cwd=Path(__file__).resolve().parents[1],
            env={
                **{key: os.environ[key] for key in ('PATH', 'SYSTEMROOT') if key in os.environ},
                'PYTHONDONTWRITEBYTECODE': '1',
                'API_ID': '12345',
                'ADMINS': '34567',
                'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
            },
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_rotating_fsub_gates_both_file_link_and_retry_and_routes_join_updates(self):
        script = textwrap.dedent('''
            import asyncio
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch

            from pyrogram import enums
            from plugins import commands, mnbots, random_fsub as plugin
            from random_fsub import rotation

            async def check():
                assert commands.RANDOM_FSUB
                user = NS(id=7, mention='User')
                file_id = 'BAADAgADt3oABi5qAAYWBA'
                media = NS(file_id=file_id, file_name='Title', file_size=100, caption=None)
                message = NS(command=['start', f'filep_{file_id}'], from_user=user,
                             chat=NS(type=enums.ChatType.PRIVATE), reply_text=AsyncMock(), delete=AsyncMock())
                client = NS(get_chat_member=AsyncMock(side_effect=Exception('not a member')))
                retry = NS(data=f'checksubp#{file_id}', from_user=user, message=message,
                           answer=AsyncMock(), edit_message_text=AsyncMock())
                with patch.object(commands.db, 'is_user_exist', AsyncMock(return_value=True)), \\
                     patch.object(commands, 'get_file_details', AsyncMock(return_value=[media])), \\
                     patch.object(plugin, 'get_fixed_fsub_channels', AsyncMock(return_value=[-10001])), \\
                     patch.object(plugin, 'is_subscribed', AsyncMock(side_effect=[False, False, True])), \\
                     patch.object(plugin, 'create_invite_links', AsyncMock(return_value={-10001: 'https://t.me/fixed'})), \\
                     patch.object(rotation, 'challenge', AsyncMock(side_effect=[(-10002, 'https://t.me/+rotating'),
                                                                                  (-10002, 'https://t.me/+rotating'), None])), \\
                     patch.object(commands, 'send_file_to_user', AsyncMock()) as send:
                    await commands.start(client, message)
                    rows = message.reply_text.await_args.kwargs['reply_markup'].inline_keyboard
                    assert rows[0][0].url == 'https://t.me/fixed'
                    assert rows[1][0].url == 'https://t.me/+rotating'
                    assert rows[2][0].callback_data == retry.data
                    send.assert_not_awaited()
                    await commands.checksub_callback(client, retry)
                    retry.edit_message_text.assert_awaited_once()
                    send.assert_not_awaited()
                    await commands.checksub_callback(client, retry)
                    send.assert_awaited_once()
                    assert send.await_args.kwargs['protect_content_flag'] is True
                with patch.object(mnbots, 'get_fixed_fsub_channels', AsyncMock(return_value=[-10001])), \\
                     patch.object(rotation, 'record_join_request', AsyncMock()) as record:
                    await mnbots.join_request_handler(client, NS(from_user=user, chat=NS(id=-10002),
                        invite_link=NS(invite_link='https://t.me/+rotating')))
                    record.assert_awaited_once_with(7, -10002, 'https://t.me/+rotating', fixed_channels=[-10001])

            asyncio.run(check())
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script],
            cwd=Path(__file__).resolve().parents[1],
            env={
                **{key: os.environ[key] for key in ('PATH', 'SYSTEMROOT') if key in os.environ},
                'PYTHONDONTWRITEBYTECODE': '1',
                'API_ID': '12345',
                'RANDOM_FSUB': 'true',
                'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
            },
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
