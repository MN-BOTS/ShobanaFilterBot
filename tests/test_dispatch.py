"""A wildcard handler must not swallow the admin commands.

pyrogram stops at the first handler that matches an update, so a handler like
"any private message from an admin" answers /stats, /storage and /migrate with its
own callback and the real command never runs. This checks each command still
reaches its own handler.
"""

import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

SCRIPT = textwrap.dedent('''
    import asyncio, logging
    from datetime import datetime
    logging.basicConfig(level=logging.ERROR)

    COMMANDS = {
        '/stats': 'get_stats',
        '/storage': 'storage_status',
        '/migrate': 'migrate_cmd',
        '/deletext': 'deletext_cmd',
        '/mongo': 'start_mongo_send',
        '/ping': 'ping',
    }

    async def main():
        import bot
        from pyrogram import enums
        from pyrogram.handlers import MessageHandler
        from pyrogram.types import Chat, Message, MessageEntity, User

        app = bot.Bot()
        app.load_plugins()
        await asyncio.sleep(0.3)
        groups = [[h for h in group if isinstance(h, MessageHandler)]
                  for group in app.dispatcher.groups.values()]

        def message(text, user_id=123):
            return Message(
                id=10, client=app, chat=Chat(id=user_id, type=enums.ChatType.PRIVATE),
                from_user=User(id=user_id, first_name='admin', is_bot=False),
                text=text, date=datetime.now(),
                entities=[MessageEntity(type=enums.MessageEntityType.BOT_COMMAND,
                                        offset=0, length=len(text))])

        async def first(text):
            for group in groups:
                for handler in group:
                    if await handler.check(app, message(text)):
                        return getattr(handler.callback, '__name__', '?')
            return None

        for command, expected in COMMANDS.items():
            found = await first(command)
            assert found == expected, f'{command} goes to {found}, not {expected}'
        print('OK')

    asyncio.run(main())
''')


class DispatchTest(unittest.TestCase):
    def test_every_admin_command_reaches_its_own_handler(self):
        root = Path(__file__).resolve().parents[1]
        env = {**os.environ,
               'API_ID': '12345',
               'API_HASH': '0123456789abcdef0123456789abcdef',
               'BOT_TOKEN': '12345:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA',
               'ADMINS': '123',
               'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
               'DATABASE_NAME': 'Cluster0',
               'PYTHONDONTWRITEBYTECODE': '1'}
        result = subprocess.run([sys.executable, '-c', SCRIPT], cwd=str(root), env=env,
                                capture_output=True, text=True, timeout=120)
        self.assertIn('OK', result.stdout, result.stdout + result.stderr)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
