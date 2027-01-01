import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class RuntimeSettingsTest(unittest.TestCase):
    """Admin-panel settings must survive a restart."""

    def test_saved_settings_are_restored_and_junk_is_ignored(self):
        script = textwrap.dedent('''
            import asyncio
            from unittest.mock import patch
            from plugins import new_updates as nu

            class FakeDB:
                def __init__(self):
                    self.saved = {}
                async def set_runtime_config(self, values):
                    self.saved = dict(values)
                async def get_runtime_config(self):
                    return dict(self.saved)

            async def check():
                fake = FakeDB()
                with patch.object(nu, 'db', fake):
                    nu.set_runtime_update_config('CHANNEL_SEND_MODE', 'grouped')
                    nu.set_runtime_update_config('GROUP_SIZE', 25)
                    nu.set_runtime_update_config('SEND_DELAY', 1.5)
                    await nu.save_runtime_config()

                    # A restart: module globals go back to their defaults.
                    nu.CHANNEL_SEND_MODE = 'individual'
                    nu.GROUP_SIZE = 10
                    nu.SEND_DELAY = 0.5

                    await nu.load_runtime_config()
                    cfg = nu.get_runtime_update_config()
                    assert cfg['CHANNEL_SEND_MODE'] == 'grouped', cfg
                    assert cfg['GROUP_SIZE'] == 25, cfg
                    assert cfg['SEND_DELAY'] == 1.5, cfg

                    # Junk in the database must not break startup.
                    fake.saved = {'CHANNEL_SEND_MODE': 'nonsense', 'GROUP_SIZE': 'abc',
                                  'UNKNOWN_KEY': 1}
                    nu.CHANNEL_SEND_MODE = 'individual'
                    nu.GROUP_SIZE = 10
                    await nu.load_runtime_config()
                    assert nu.CHANNEL_SEND_MODE == 'individual'
                    assert nu.GROUP_SIZE == 10

                    # A database error is survivable too.
                    async def boom():
                        raise RuntimeError('down')
                    fake.get_runtime_config = boom
                    await nu.load_runtime_config()

            asyncio.run(check())
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, 'API_ID': '12345', 'ADMINS': '123',
                 'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
                 'PYTHONDONTWRITEBYTECODE': '1'},
            capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_startup_hook_takes_the_client(self):
        # bot.py calls each hook with the client: a hook without a parameter
        # silently failed and the settings were never restored.
        script = textwrap.dedent('''
            import inspect

            from plugins import mongo_sender, new_updates

            for hook in (new_updates.load_runtime_config,
                         new_updates.resume_pending_updates,
                         mongo_sender.auto_resume):
                inspect.signature(hook).bind("client")
                print("ok", hook.__name__)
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
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
