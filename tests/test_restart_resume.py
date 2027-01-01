import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class RestartResumeTest(unittest.TestCase):
    """A restart must not need an admin to type /mongo resume."""

    def test_unfinished_mongo_job_resumes_without_a_command(self):
        script = textwrap.dedent('''
            import asyncio
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch
            from plugins import mongo_sender as sender

            class Checkpoints:
                def __init__(self, doc):
                    self.doc = doc
                async def find_one(self, query):
                    return self.doc

            DOC = {'owner': 7, 'targets': [[-100123, None]], 'limit': 5, 'phase': 'running',
                   'attempted': 2, 'sent': 2, 'failed': 0, 'counts': {'-100123': 2},
                   'last_id': 'file01', 'position': 2, 'identities': ['id']}

            async def fake_send(client, message, job):
                started.append((message, job))

            async def check():
                global started
                sender._job = None
                started = []
                client = NS(send_message=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, '_checkpoint_collection', return_value=Checkpoints(DOC)), \\
                     patch.object(sender, '_send', side_effect=fake_send):
                    await sender.auto_resume(client)
                    await asyncio.sleep(0)
                assert started, 'the job was not resumed'
                message, job = started[0]
                assert message is None, 'the resume must not fake an admin message'
                assert job.attempted == 2 and job.last_id == 'file01'
                assert job.phase == 'running' and sender._job is job
                client.send_message.assert_awaited_once()
                assert client.send_message.await_args.args[0] == 7

                # A finished job is left alone.
                sender._job = None
                started = []
                client = NS(send_message=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, '_checkpoint_collection',
                                  return_value=Checkpoints({**DOC, 'phase': 'complete'})):
                    await sender.auto_resume(client)
                assert sender._job is None and not started
                client.send_message.assert_not_awaited()

                # No checkpoint at all: nothing happens, nothing crashes.
                sender._job = None
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, '_checkpoint_collection', return_value=Checkpoints(None)):
                    await sender.auto_resume(client)
                assert sender._job is None

            started = []
            asyncio.run(check())
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, 'API_ID': '12345', 'ADMINS': '123',
                 'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
                 'PYTHONDONTWRITEBYTECODE': '1'},
            capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ResumeAfterRebalanceTest(unittest.TestCase):
    """A catalog rebalanced by /migrate must not block a resume."""

    def test_a_rebalanced_catalog_resumes_instead_of_refusing(self):
        script = textwrap.dedent('''
            import asyncio
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch
            from plugins import mongo_sender as sender

            class Checkpoints:
                async def find_one(self, query):
                    return {'owner': 7, 'targets': [[-100123, None]], 'limit': 5,
                            'phase': 'running', 'attempted': 2, 'sent': 2, 'failed': 0,
                            'counts': {}, 'last_id': 'file01', 'position': 2,
                            'identities': ['a', 'b'], 'elapsed': 90}

            async def fake_send(client, message, job):
                started.append(job)

            async def check():
                global started
                sender._job = None
                started = []
                client = NS(send_message=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, '_checkpoint_collection', return_value=Checkpoints()), \\
                     patch.object(sender, '_send', side_effect=fake_send):
                    await sender.auto_resume(client)
                    await asyncio.sleep(0)
                assert started, 'a rebalanced catalog must still resume'
                job = started[0]
                assert job.last_id == 'file01' and job.elapsed == 90
                assert job.phase == 'running' and sender._job is job
                text = client.send_message.await_args.args[1]
                assert 'Resumed' in text, text

            started = []
            asyncio.run(check())
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, 'API_ID': '12345', 'ADMINS': '123',
                 'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
                 'PYTHONDONTWRITEBYTECODE': '1'},
            capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class ResumeCommandTest(unittest.TestCase):
    """/mongo resume continues at once and keeps the elapsed time."""

    def test_resume_starts_sending_without_a_second_confirmation(self):
        script = textwrap.dedent('''
            import asyncio
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch
            from pyrogram import enums
            from plugins import mongo_sender as sender

            async def fake_send(client, message, job):
                started.append(job)

            class Checkpoints:
                async def find_one(self, query):
                    return {'owner': 7, 'targets': [[-100123, None]], 'limit': 5,
                            'phase': 'running', 'attempted': 2, 'sent': 2, 'failed': 0,
                            'counts': {}, 'last_id': 'file01', 'position': 2,
                            'identities': ['a'], 'elapsed': 3600}

            async def check():
                global started
                sender._job = None
                started = []
                message = NS(command=['mongo', 'resume'], from_user=NS(id=7),
                              reply_text=AsyncMock(), text='')
                message.reply_text.return_value = NS(edit_text=AsyncMock())
                client = NS(send_message=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, '_checkpoint_collection', return_value=Checkpoints()), \\
                     patch.object(sender, '_send', side_effect=fake_send):
                    await sender.start_mongo_send(client, message)
                    await asyncio.sleep(0)
                assert started, '/mongo resume must start sending'
                job = started[0]
                assert job.phase == 'running' and job.last_id == 'file01'
                text = message.reply_text.await_args.args[0]
                assert 'Continuing after the last sent file' in text, text
                assert 'Elapsed: 3600s' in text, text
                assert 'awaiting confirmation' not in text, text

            started = []
            asyncio.run(check())
        ''')
        result = subprocess.run(
            [sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, 'API_ID': '12345', 'ADMINS': '123',
                 'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
                 'PYTHONDONTWRITEBYTECODE': '1'},
            capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
