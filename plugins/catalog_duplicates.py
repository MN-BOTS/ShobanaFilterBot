"""Private bot-admin preview and confirmation for duplicate catalog cleanup."""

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
from database.ia_filterdb import duplicate_cleanup_catalog
from info import ADMINS

logger = logging.getLogger(__name__)
_admins = filters.user(ADMINS)
_PREVIEW_TTL = 600
_task = None
_pending = None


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


def _background(coroutine):
    task = asyncio.create_task(coroutine)

    def done(completed):
        if not completed.cancelled() and (error := completed.exception()) is not None:
            logger.error('Could not report duplicate cleanup status', exc_info=error)

    task.add_done_callback(done)
    return task


async def _scan(message, catalog):
    global _pending
    status = await message.reply_text('Scanning indexed file IDs for exact duplicates. Nothing will be deleted without confirmation.')
    try:
        collections, target, invalidate, delete_lock = catalog
        collections = primary_collections(collections)
        identities = await collection_ids(collections)
        plan = await find_duplicates(collections, target)
        if not plan.copies:
            return await status.edit_text('No exact cross-database duplicate file IDs found.')
        token = secrets.token_urlsafe(8)
        _pending = PendingCleanup(message.from_user.id, token, time.monotonic() + _PREVIEW_TTL,
                                  collections, identities, plan, invalidate, delete_lock)
        suffix = '\nThe preview is capped; run /dedup again afterward to check for more.' if plan.capped else ''
        await status.edit_text(
            f'Found {plan.copies} extra catalog copies across {len(plan.groups)} file IDs. '
            'One record per ID will be kept. Telegram files are not deleted.' + suffix + '\nConfirm within 10 minutes.',
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton('Delete duplicate records', callback_data=f'dedup:apply:{token}'),
                InlineKeyboardButton('Cancel', callback_data=f'dedup:cancel:{token}'),
            ]]),
        )
    except ValueError as error:
        _pending = None
        await status.edit_text(f'Cleanup could not start: {error}. No records were deleted.')
    except Exception:
        _pending = None
        logger.exception('Duplicate catalog scan failed')
        await status.edit_text('Duplicate scan failed. No records were deleted. Check the service logs.')


@Client.on_message(filters.command('dedup') & filters.private & filters.incoming & _admins)
async def start_duplicate_cleanup(client, message):
    global _task, _pending
    if _task is not None and not _task.done():
        return await message.reply_text('A duplicate cleanup is already running.')
    if _pending is not None and time.monotonic() < _pending.expires:
        return await message.reply_text('A cleanup preview is already open. Confirm it, cancel it, or wait for it to expire.')
    _pending = None
    catalog = duplicate_cleanup_catalog()
    if catalog is None:
        return await message.reply_text(
            'There are no cross-database copies to check in this setup. PostgreSQL and a single MongoDB '
            'catalog already enforce unique file IDs. Files with different IDs are never deleted as guesses.'
        )
    _task = _background(_scan(message, catalog))


async def _apply(message, pending):
    try:
        async with pending.delete_lock:
            count = await delete_duplicates(pending.collections, pending.plan, pending.identities,
                                            on_delete=pending.invalidate)
        await message.edit_text(f'Cleanup finished. Removed {count} duplicate catalog records. No Telegram messages were deleted.')
    except ValueError as error:
        await message.edit_text(f'Cleanup stopped: {error}. Run /dedup for a new preview.')
    except Exception:
        logger.exception('Duplicate catalog cleanup failed')
        await message.edit_text('Cleanup stopped after a database error. Some copies may have been removed. Run /dedup to check again.')


async def handle_duplicate_confirmation(client, query):
    global _task, _pending
    parts = query.data.split(':', 2)
    if len(parts) != 3 or parts[1] not in ('apply', 'cancel'):
        return await query.answer('Invalid cleanup action.', show_alert=True)
    pending = _pending
    if (not pending or not query.message or query.message.chat.type != enums.ChatType.PRIVATE
            or not query.from_user or query.from_user.id != pending.owner
            or not await _admins(client, query) or parts[2] != pending.token):
        return await query.answer('This cleanup preview is not available to you.', show_alert=True)
    if time.monotonic() >= pending.expires:
        _pending = None
        return await query.answer('This preview expired. Run /dedup again.', show_alert=True)
    if parts[1] == 'cancel':
        _pending = None
        await query.answer('Canceled.')
        return await query.message.edit_text('Duplicate cleanup canceled. Nothing was deleted.')
    _pending = None  # Consume before awaiting; a second tap cannot start another job.
    _task = _background(_apply(query.message, pending))
    await query.answer('Cleanup started.')
