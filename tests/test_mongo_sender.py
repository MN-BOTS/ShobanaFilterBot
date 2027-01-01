import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class MongoSenderTest(unittest.TestCase):
    def test_round_robin_limits_floodwait_stop_and_admin_controls(self):
        script = textwrap.dedent('''
            import asyncio
            import time
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch
            from pyrogram import enums
            from pyrogram.errors import FloodWait
            from plugins import mongo_sender as sender

            async def records(_, *, after=None):
                for i in range(20):
                    if not after or f'file{i:02}' > after:
                        yield {'_id': f'file{i:02}', 'file_name': f'file {i}'}

            async def no_wait(job, seconds):
                return

            async def check():
                targets, total = sender._parse(['/mongo', '-100123:2', '-100456:1', '--limit', '8'])
                assert total == 8 and targets == ((-100123, 2), (-100456, 1))
                for bad in (['/mongo', '123'], ['/mongo', '-1001:0'], ['/mongo', '-1001', '-1001'], ['/mongo', '-1001', '--limit', '0']):
                    try: sender._parse(bad)
                    except ValueError: pass
                    else: raise AssertionError(bad)
                job = sender.SendJob(123, 'token', targets, total)
                job.phase = 'running'
                client = NS(send_cached_media=AsyncMock(side_effect=[FloodWait(2), None, None, None]))
                message = NS(edit_text=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, 'primary_collections', side_effect=lambda x: x), \\
                     patch.object(sender, 'collection_ids', AsyncMock(return_value=('id',))), \\
                     patch.object(sender, 'iter_unique_catalog', records), \\
                     patch.object(sender, '_save_checkpoint', AsyncMock()) as save, \\
                     patch.object(sender, '_wait', no_wait):
                    await sender._send(client, message, job)
                calls = client.send_cached_media.await_args_list
                assert [c.args[0] for c in calls] == [-100123, -100123, -100456, -100123]
                assert [c.args[1] for c in calls] == ['file00', 'file00', 'file01', 'file02']
                assert (job.sent, job.failed, job.attempted, job.phase) == (3, 0, 3, 'complete')
                assert job.counts == {-100123: 2, -100456: 1}
                assert job.last_id == 'file02' and save.await_count >= 4
                restored = sender._restore({'owner': 123, 'targets': [[-100123, 2]], 'limit': 8, 'last_id': 'file2', 'counts': {'-100123': 2}, 'position': 3})
                assert restored.last_id == 'file2' and restored.counts[-100123] == 2 and restored.position == 3

                # The saved key and round-robin position survive a restart.
                checkpoint = {'owner': 123, 'targets': [[-100123, None], [-100456, None]],
                              'limit': 3, 'last_id': 'file00', 'position': 1,
                              'attempted': 1, 'sent': 1, 'counts': {'-100123': 1},
                              'identities': ['id']}
                restored = sender._restore(checkpoint)
                restored.phase = 'running'
                client = NS(send_cached_media=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, 'primary_collections', side_effect=lambda x: x), \\
                     patch.object(sender, 'collection_ids', AsyncMock(return_value=('id',))), \\
                     patch.object(sender, 'iter_unique_catalog', records), \\
                     patch.object(sender, '_save_checkpoint', AsyncMock()), \\
                     patch.object(sender, '_wait', no_wait):
                    await sender._send(client, message, restored)
                assert [c.args[:2] for c in client.send_cached_media.await_args_list] == [(-100456, 'file01'), (-100123, 'file02')]
                assert restored.sent == 3 and restored.phase == 'complete'

                # A rebalanced catalog continues instead of calling the job dead:
                # the position is an _id cursor and the note says what changed.
                restored = sender._restore(checkpoint)
                client = NS(send_cached_media=AsyncMock())
                with patch.object(sender, 'mongo_maintenance_collections', return_value=(object(),)), \\
                     patch.object(sender, 'primary_collections', side_effect=lambda x: x), \\
                     patch.object(sender, 'collection_ids', AsyncMock(return_value=('different-id', 'extra-id'))), \\
                     patch.object(sender, 'iter_unique_catalog', records), \\
                     patch.object(sender, '_save_checkpoint', AsyncMock()), \\
                     patch.object(sender, '_wait', no_wait):
                    await sender._send(client, message, restored)
                assert [c.args[:2] for c in client.send_cached_media.await_args_list] == [(-100456, 'file01'), (-100123, 'file02')]
                assert restored.phase == 'complete'
                assert 'now spans 2 database(s)' in restored.notice
                # Elapsed time is carried across runs, not reset to zero.
                assert restored.elapsed >= 0 and restored.started is None

                job = sender.SendJob(123, 'token', ((-100123, None),), None)
                sender._job = job
                msg = NS(chat=NS(type=enums.ChatType.PRIVATE), reply_text=AsyncMock(), edit_text=AsyncMock())
                query = NS(data='mongo:status:token', from_user=NS(id=999), message=msg, answer=AsyncMock())
                await sender.handle_mongo_callback(None, query)
                assert query.answer.await_args.kwargs['show_alert'] is True
                msg.reply_text.assert_not_awaited()
                query.from_user = NS(id=123)
                await sender.handle_mongo_callback(None, query)
                msg.reply_text.assert_awaited_once()
                job.phase = 'running'
                query.data = 'mongo:stop:token'
                await sender.handle_mongo_callback(None, query)
                assert job.stop.is_set() and job.phase == 'stopping'
                job.phase = 'awaiting confirmation'
                job.created = time.monotonic() - 601
                query.data = 'mongo:start:token'
                await sender.handle_mongo_callback(None, query)
                assert sender._task is None

            asyncio.run(check())
        ''')
        result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
                                env={**os.environ, 'API_ID': '12345', 'ADMINS': '123',
                                     'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
                                     'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
