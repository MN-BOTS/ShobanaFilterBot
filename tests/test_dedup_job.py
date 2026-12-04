import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class DedupJobTest(unittest.TestCase):
    def test_batches_progress_resume_and_authorization(self):
        script = textwrap.dedent('''
            import asyncio
            import time
            from types import SimpleNamespace as NS
            from unittest.mock import AsyncMock, patch
            from pyrogram import enums
            from database.catalog_duplicates import DuplicatePlan
            from plugins import catalog_duplicates as dedup

            async def check():
                job = dedup.CleanupJob(123, 'token', started=time.monotonic(), scanned=3, groups=1, found=1)
                dedup._job = job
                plan = DuplicatePlan((('A', 0, (1,)),), 1, True)
                pending = dedup.PendingCleanup(123, 'token', time.monotonic()+600, ('a', 'b'), ('id1', 'id2'),
                                               plan, lambda: None, asyncio.Lock(), lambda _: 0)
                messages = NS(edit_text=AsyncMock(), reply_text=AsyncMock(), chat=NS(type=enums.ChatType.PRIVATE))
                async def delete(collections, batch, ids, *, on_delete, on_batch):
                    assert pending.delete_lock.locked()
                    on_batch(batch.copies)
                    return batch.copies
                async def find(collections, target, *, after, whole_groups, on_scan, on_match):
                    assert after == 'A' and whole_groups
                    await on_scan(2)
                    on_match(1)
                    return DuplicatePlan((('B', 0, (1,)),), 1, False)
                with patch.object(dedup, 'delete_duplicates', delete), \\
                     patch.object(dedup, 'find_duplicates', find):
                    await dedup._apply(messages, pending)
                assert (job.scanned, job.found, job.groups, job.deleted, job.skipped, job.phase) == (5, 2, 2, 2, 0, 'complete')
                assert 'Catalog records deleted: 2' in dedup._stats(job)
                query = NS(data='dedup:status:token', message=messages, from_user=NS(id=999), answer=AsyncMock())
                await dedup.handle_duplicate_confirmation(None, query)
                messages.reply_text.assert_not_awaited()
                query.from_user = NS(id=123)
                await dedup.handle_duplicate_confirmation(None, query)
                messages.reply_text.assert_awaited_once()
                job.phase = 'scanning preview'
                query.data = 'dedup:stop:token'
                await dedup.handle_duplicate_confirmation(None, query)
                assert job.stop
            asyncio.run(check())
        ''')
        result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
                                env={**os.environ, 'API_ID': '12345', 'ADMINS': '123',
                                     'DATABASE_URI': 'mongodb://127.0.0.1:27017/?connect=false',
                                     'PYTHONDONTWRITEBYTECODE': '1'}, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
