"""Bounded background maintenance of exact cross-shard duplicates."""
import asyncio
from dataclasses import dataclass
import logging
import secrets
import time
from typing import Callable

from pyrogram import Client, enums, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.catalog_duplicates import (
    DuplicatePlan, collection_ids, delete_duplicates, find_duplicates, primary_collections,
)
from database.ia_filterdb import duplicate_cleanup_catalog, mongo_maintenance_collections
from info import ADMINS

logger = logging.getLogger(__name__)
_admins = filters.user(ADMINS)
_PREVIEW_TTL = 600
_task = None
_pending = None
_job = None
_review_next = None


@dataclass(frozen=True)
class PendingCleanup:
    owner: int
    token: str
    expires: float
    collections: tuple
    identities: tuple
    plan: DuplicatePlan
    invalidate: Callable[[], None]
    delete_lock: asyncio.Lock
    target: Callable[[str], int] = None


@dataclass
class CleanupJob:
    owner: int
    token: str
    phase: str = 'scanning preview'
    scanned: int = 0
    groups: int = 0
    found: int = 0
    deleted: int = 0
    skipped: int = 0
    started: float = 0
    stop: bool = False
    error: str = ''


class Stopped(Exception):
    pass


def _controls(job, *, stop=True):
    buttons = [InlineKeyboardButton('Status', callback_data=f'dedup:status:{job.token}')]
    if stop:
        buttons.append(InlineKeyboardButton('Stop', callback_data=f'dedup:stop:{job.token}'))
    return InlineKeyboardMarkup([buttons])


def _stats(job):
    elapsed = int(time.monotonic() - job.started)
    return (f'State: {job.phase}\nRecords scanned: {job.scanned}\n'
            f'Duplicate IDs found: {job.groups}\nExtra copies found: {job.found}\n'
            f'Catalog records deleted: {job.deleted}\nNot deleted / skipped: {job.skipped}\n'
            f'Elapsed: {elapsed}s' + (f'\nNote: {job.error}' if job.error else '') +
            '\nCounts are for this run, held in memory; a restart clears them.')


def _background(coroutine):
    task = asyncio.create_task(coroutine)
    def done(completed):
        if not completed.cancelled() and (error := completed.exception()) is not None:
            logger.error('Could not report duplicate cleanup status', exc_info=error)
    task.add_done_callback(done)
    return task


async def _progress(job, count):
    job.scanned += count
    if job.stop:
        raise Stopped()
    # Bound background scan throughput and give interactive searches priority.
    if job.scanned % 256 < count:
        await asyncio.sleep(0.05)


def _match(job, copies):
    job.groups += 1
    job.found += copies


async def _scan(message, catalog):
    global _pending
    job = _job
    status = await message.reply_text('Scanning exact IDs for a preview. Nothing will be deleted without confirmation.',
                                      reply_markup=_controls(job))
    try:
        collections, target, invalidate, delete_lock = catalog
        collections = primary_collections(collections)
        identities = await collection_ids(collections)
        plan = await find_duplicates(collections, target, whole_groups=True,
                                     on_scan=lambda n: _progress(job, n), on_match=lambda n: _match(job, n))
        if not plan.copies:
            job.phase = 'complete (no duplicates)'
            return await status.edit_text('No exact cross-database duplicate file IDs found.', reply_markup=_controls(job, stop=False))
        _pending = PendingCleanup(message.from_user.id, job.token, time.monotonic() + _PREVIEW_TTL,
                                  collections, identities, plan, invalidate, delete_lock, target)
        job.phase = 'awaiting confirmation'
        suffix = '\nPreview capped; confirmation continues through the remaining catalog in bounded batches.' if plan.capped else ''
        await status.edit_text(
            f'Preview: {plan.copies} extra copies across {len(plan.groups)} exact file IDs. '
            'Confirmation deletes exact-ID duplicates across the entire catalog, keeping one copy per ID. '
            'Telegram posts are not deleted.' + suffix + '\nConfirm within 10 minutes.',
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton('Delete exact duplicates', callback_data=f'dedup:apply:{job.token}'),
                InlineKeyboardButton('Cancel', callback_data=f'dedup:cancel:{job.token}'),
            ], [InlineKeyboardButton('Status', callback_data=f'dedup:status:{job.token}')]]),
        )
    except Stopped:
        job.phase = 'stopped'
        await status.edit_text('Scan stopped; no records deleted.', reply_markup=_controls(job, stop=False))
    except Exception as error:
        _pending = None
        job.phase = 'failed'
        job.error = 'Scan failed; check logs.'
        logger.exception('Duplicate catalog scan failed')
        await status.edit_text(f'Scan failed: {error if isinstance(error, ValueError) else "check logs"}. No records deleted.',
                               reply_markup=_controls(job, stop=False))


@Client.on_message(filters.command('dedup') & filters.private & filters.incoming & _admins)
async def start_duplicate_cleanup(client, message):
    global _task, _pending, _job
    if len(message.command) > 1 and message.command[1].lower() == 'review':
        if len(message.command) > 3 or (len(message.command) == 3 and message.command[2].lower() != 'next'):
            return await message.reply_text('Use /dedup review or /dedup review next.')
        return await start_review(message, next_page=len(message.command) == 3)
    if len(message.command) > 1:
        return await message.reply_text('Use /dedup or /dedup review.')
    if _task is not None and not _task.done():
        return await message.reply_text('A duplicate scan or cleanup is already running.', reply_markup=_controls(_job))
    if _pending is not None and time.monotonic() < _pending.expires:
        return await message.reply_text('A cleanup preview is open. Confirm it, cancel it, or wait for it to expire.')
    _pending = None
    catalog = duplicate_cleanup_catalog()
    if catalog is None:
        return await message.reply_text(
            'There are no cross-database copies to check in this setup. PostgreSQL and a single MongoDB '
            'catalog already enforce unique file IDs. Use /dedup review to look for possible matches.')
    _job = CleanupJob(message.from_user.id, secrets.token_urlsafe(8), started=time.monotonic())
    _task = _background(_scan(message, catalog))


async def _apply(message, pending):
    job = _job
    job.phase = 'deleting exact duplicates'
    plan = pending.plan
    try:
        while True:
            if job.stop:
                raise Stopped()
            def record_delete(count):
                job.deleted += count
            # Do not hold the shared catalog-delete lock for a whole preview.
            # Interactive deletions can run between small, paced write batches.
            for offset in range(0, len(plan.groups), 100):
                if job.stop:
                    raise Stopped()
                groups = plan.groups[offset:offset + 100]
                batch = DuplicatePlan(groups, sum(len(item[2]) for item in groups), False)
                async with pending.delete_lock:
                    before = job.deleted
                    await delete_duplicates(pending.collections, batch, pending.identities,
                                            on_delete=pending.invalidate, on_batch=record_delete)
                job.skipped += batch.copies - (job.deleted - before)
                await asyncio.sleep(0.1)
            if not plan.capped:
                break
            await asyncio.sleep(0.2)
            job.phase = 'scanning remaining catalog'
            plan = await find_duplicates(pending.collections, pending.target, after=plan.groups[-1][0],
                                         whole_groups=True, on_scan=lambda n: _progress(job, n),
                                         on_match=lambda n: _match(job, n))
            job.phase = 'deleting exact duplicates'
        job.phase = 'complete'
        await message.edit_text('Cleanup complete.\n' + _stats(job), reply_markup=_controls(job, stop=False))
    except Stopped:
        job.phase = 'stopped'
        await message.edit_text('Cleanup stopped between batches.\n' + _stats(job), reply_markup=_controls(job, stop=False))
    except Exception as error:
        job.phase = 'failed'
        job.error = str(error) if isinstance(error, ValueError) else 'Database error; check logs. Some writes may have succeeded.'
        logger.exception('Duplicate catalog cleanup failed')
        await message.edit_text('Cleanup stopped.\n' + _stats(job), reply_markup=_controls(job, stop=False))


async def handle_duplicate_confirmation(client, query):
    global _task, _pending
    parts = query.data.split(':', 2)
    if len(parts) != 3 or parts[1] not in ('apply', 'cancel', 'status', 'stop'):
        return await query.answer('Invalid cleanup action.', show_alert=True)
    job = _job
    if (not job or not query.message or query.message.chat.type != enums.ChatType.PRIVATE
            or not query.from_user or query.from_user.id != job.owner
            or not await _admins(client, query) or parts[2] != job.token):
        return await query.answer('This cleanup is not available to you.', show_alert=True)
    if parts[1] == 'status':
        await query.answer()
        return await query.message.reply_text(_stats(job), reply_markup=_controls(job, stop=job.phase in ('scanning preview', 'reviewing possible matches', 'deleting exact duplicates', 'scanning remaining catalog')))
    if parts[1] == 'stop':
        if job.phase == 'awaiting confirmation':
            _pending = None
            job.phase = 'canceled'
            return await query.answer('Preview canceled; nothing was deleted.', show_alert=True)
        job.stop = True
        return await query.answer('Stop requested; the current database batch will finish.', show_alert=True)
    pending = _pending
    if not pending or pending.token != job.token or time.monotonic() >= pending.expires:
        _pending = None
        return await query.answer('This preview expired. Run /dedup again.', show_alert=True)
    if parts[1] == 'cancel':
        _pending = None
        job.phase = 'canceled'
        await query.answer('Canceled.')
        return await query.message.edit_text('Duplicate cleanup canceled. Nothing was deleted.', reply_markup=_controls(job, stop=False))
    _pending = None
    _task = _background(_apply(query.message, pending))
    await query.answer('Cleanup started.')


async def start_review(message, *, next_page=False):
    global _task, _job, _review_next
    if _task is not None and not _task.done():
        return await message.reply_text('A duplicate scan or cleanup is already running.', reply_markup=_controls(_job))
    if _pending is not None and time.monotonic() < _pending.expires:
        return await message.reply_text('Finish or cancel the open cleanup preview first.')
    collections = mongo_maintenance_collections()
    if not collections:
        return await message.reply_text('The read-only similarity review currently requires MongoDB.')
    if next_page and (not _review_next or _review_next['owner'] != message.from_user.id):
        return await message.reply_text('No review continuation is available for you. Start with /dedup review.')
    continuation = _review_next if next_page else None
    if not next_page:
        _review_next = None
    _job = CleanupJob(message.from_user.id, secrets.token_urlsafe(8), phase='reviewing possible matches', started=time.monotonic())
    _task = _background(_review(message, collections, _job, continuation))


async def _review(message, collections, job, continuation=None):
    global _review_next
    from database.duplicate_review import review_candidates
    status = await message.reply_text('Reviewing same-name, same-size records. Nothing will be deleted.', reply_markup=_controls(job))
    try:
        collections = primary_collections(collections)
        identities = await collection_ids(collections)  # Reject aliases.
        if continuation and continuation['identities'] != identities:
            raise ValueError('Catalog collections changed; start a new /dedup review.')
        candidates, _, checkpoint = await review_candidates(
            collections, on_scan=lambda n: _progress(job, n),
            after=continuation['after'] if continuation else None,
            carry=continuation['carry'] if continuation else None,
        )
        _review_next = ({'owner': job.owner, 'identities': identities, 'after': checkpoint[0], 'carry': checkpoint[1]}
                        if checkpoint else None)
        job.groups = len(candidates)
        job.phase = 'review complete'
        lines = ['Possible matches only; different IDs are NOT deleted. Same name and size do not prove identical content.']
        for name, size, ids, count in candidates:
            safe_ids = [file_id if len(file_id) <= 150 else file_id[:150] + '… (truncated)' for file_id in ids]
            lines.append(f'\n{name[:80]} ({size} bytes): {count}{"+" if count == 4 else ""} distinct IDs\n' + '\n'.join(safe_ids))
        if not candidates:
            lines.append('\nNo complete candidate groups found in the scanned range.')
        if checkpoint:
            lines.append('\nPartial page: use /dedup review next to continue. Progress is lost on bot restart.')
        chunks = []
        current = ''
        for line in lines:
            if current and len(current) + len(line) + 1 > 3500:
                chunks.append(current)
                current = ''
            current += ('\n' if current else '') + line
        if current:
            chunks.append(current)
        await status.edit_text(chunks[0], parse_mode=enums.ParseMode.DISABLED,
                               reply_markup=_controls(job, stop=False))
        for chunk in chunks[1:]:
            await message.reply_text(chunk, parse_mode=enums.ParseMode.DISABLED)
    except Stopped:
        job.phase = 'stopped'
        await status.edit_text('Review stopped; nothing was deleted.', reply_markup=_controls(job, stop=False))
    except Exception as error:
        job.phase = 'failed'
        job.error = str(error) if isinstance(error, ValueError) else 'Review failed; check logs.'
        logger.exception('Duplicate review failed')
        await status.edit_text(job.error, reply_markup=_controls(job, stop=False))
