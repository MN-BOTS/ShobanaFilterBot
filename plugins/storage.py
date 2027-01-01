"""`/storage` — where the MongoDB space went, and the safe ways to get it back."""
import asyncio
import logging
import time

from pyrogram import Client, filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from database.ia_filterdb import (
    storage_drop_unused_index, storage_report,
    storage_strip_captions,
)
from database.storage import caption_search_enabled, count as _count, size as _size
from plugins.admin_guard import reports_errors
from info import ADMINS, CUSTOM_FILE_CAPTION, USE_CAPTION_FILTER

logger = logging.getLogger(__name__)

_lock = asyncio.Lock()

_ACTIONS = {'captions': 'captions', 'caption': 'captions',
            'dropindex': 'dropindex', 'index': 'dropindex',
           }


def _is_admin(user):
    return bool(user) and (
        user.id in ADMINS or (bool(user.username) and f'@{user.username}' in ADMINS)
    )


def _index_line(name, value):
    mark = ' (unused)' if name == 'file_name' else ''
    return f'   · `{name}` {_size(value)}{mark}'


def render(rows, *, captions_used):
    lines = ['💾 **Catalog storage**', '']
    data = indexes = captions = 0
    for row in rows:
        if row.get('error'):
            lines.append(f'• `{row["name"]}` — ⚠️ {row["error"][:50]}')
            continue
        data += row.get('data') or 0
        index_bytes = sum((row.get('indexes') or {}).values())
        indexes += index_bytes
        captions += row.get('caption_bytes') or 0
        lines.append(
            f'• `{row["label"]}` `{row["name"]}` — {_size(row.get("data"))} data · '
            f'{_size(index_bytes)} indexes · {_count(row.get("documents"))} files'
        )
        for name, value in sorted((row.get('indexes') or {}).items(), key=lambda kv: -kv[1]):
            lines.append(_index_line(name, value))
    lines += [
        '',
        f'Data {_size(data)} · indexes {_size(indexes)}',
        f'Captions ≈ {_size(captions)}' + ('' if captions else ' (none stored)'),
    ]
    if not captions_used:
        lines.append('_Captions are not searched or shown by your template._')
    return '\n'.join(lines)


def buttons(rows, *, captions_used):
    has_unused = any('file_name' in (row.get('indexes') or {}) for row in rows)
    captions = sum((row.get('caption_bytes') or 0) for row in rows)
    row = []
    if has_unused:
        row.append(InlineKeyboardButton('🧹 Drop unused name index', callback_data='storage:dropindex'))
    if captions and not captions_used:
        row.append(InlineKeyboardButton(
            f'🗑 Remove captions (~{_size(captions)})', callback_data='storage:captions',
        ))
    return InlineKeyboardMarkup([row]) if row else None


def confirm_text(action, rows=None):
    if action == 'dropindex':
        return (
            '🧹 **Drop the `file_name` index?**\n\n'
            'Searches compile a word-boundary regex, which a b-tree cannot serve — '
            'the index is never read. Results do not change, and it can be recreated '
            'by setting `MONGO_FILE_NAME_INDEX=true`.\n\n'
            'Tap ✅ below, or send `/storage dropindex yes`.'
        )
    captions = sum(((row or {}).get('caption_bytes') or 0) for row in (rows or []))
    size = f' (~{_size(captions)})' if captions else ''
    return (
        f'🗑 **Remove stored captions{size}?**\n\n'
        'Caption search is off and your caption template does not use '
        '`{file_caption}`, so nothing reads these values. Delivered files keep '
        'showing their file name. The Telegram messages and their captions are '
        'untouched — only the catalog copies go, and that cannot be undone.\n\n'
        'Tap ✅ below, or send `/storage captions yes`.'
    )


def confirm_buttons(action):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton('✅ Yes, free the space', callback_data=f'storage:confirm:{action}'),
        InlineKeyboardButton('✖️ Cancel', callback_data='storage:confirm:cancel'),
    ]])


async def perform(action):
    started = time.monotonic()
    if action == 'dropindex':
        result = await storage_drop_unused_index() or {}
        text = f'🧹 Dropped the unused `file_name` index — about {_size(result.get("freed") or 0)} freed'
        if result.get('dropped'):
            text += f' on {len(result["dropped"])} shard(s)'
        if result.get('errors'):
            text += f'\n⚠️ {result["errors"][0][:80]}'
        return text
    result = await storage_strip_captions() or {}
    text = (
        f'🗑 Removed captions from {result.get("documents", 0):,} files '
        f'in {int(time.monotonic() - started)}s'
    )
    if result.get('errors'):
        text += f'\n⚠️ {result["errors"][0][:80]}'
    return text


@Client.on_message(filters.command('storage') & filters.user(ADMINS))
@reports_errors('/storage')
async def storage_status(bot: Client, message: Message):
    logger.info('/storage asked by %s', message.from_user.id if message.from_user else '?')
    args = [part.lower() for part in message.command[1:]]
    action = _ACTIONS.get(args[0]) if args else None
    if action and len(args) > 1 and args[1] in ('yes', 'confirm', 'now'):
        if _lock.locked():
            await message.reply_text('⏳ Still working, give it a moment…', quote=True)
            return
        async with _lock:
            await message.reply_text(await perform(action) + '\n\nRun `/storage` again to see the sizes.',
                                     quote=True)
        return
    if _lock.locked():
        await message.reply_text('⏳ Still working, give it a moment…', quote=True)
        return
    try:
        async with _lock:
            await _show(message, action)
    except Exception as exc:
        logger.exception('/storage failed')
        await message.reply_text(f'❌ Could not read the storage report: {str(exc)[:150]}',
                                 quote=True)


async def _show(message, action):
    status = await message.reply_text('📊 Reading the databases…', quote=True)
    try:
        rows = await asyncio.wait_for(storage_report(), timeout=15)
    except asyncio.TimeoutError:
        await status.edit_text(
            '⌛ The databases did not answer in 15 seconds — one of them is probably '
            'over its quota. Try again, or check the Atlas console.')
        return
    except Exception as exc:
        logger.exception('/storage could not read the databases')
        await status.edit_text(f'❌ Could not read the storage report: {str(exc)[:150]}')
        return
    captions_used = caption_search_enabled(USE_CAPTION_FILTER, CUSTOM_FILE_CAPTION)
    if action:
        await status.edit_text(confirm_text(action, rows),
                               reply_markup=confirm_buttons(action))
        return
    await status.edit_text(render(rows, captions_used=captions_used),
                           reply_markup=buttons(rows, captions_used=captions_used),
                           disable_web_page_preview=True)


@Client.on_callback_query(filters.regex(r'^storage:(confirm:)?(dropindex|captions|cancel)$'))
async def storage_action(bot: Client, query: CallbackQuery):
    if not _is_admin(query.from_user):
        await query.answer('Admins only', show_alert=True)
        return
    parts = query.data.split(':')
    action = parts[-1]
    try:
        if action == 'cancel':
            await query.answer('Nothing changed')
            try:
                await query.message.edit_text('✖️ Cancelled — nothing was removed.')
            except MessageNotModified:
                pass
            return
        if len(parts) == 2:  # first tap: explain, then ask again
            await query.message.reply_text(
                confirm_text(action), quote=True, reply_markup=confirm_buttons(action),
            )
            await query.answer()
            return
        if _lock.locked():
            await query.answer('Already running…', show_alert=True)
            return
        await query.answer('Working…')
        async with _lock:
            text = await perform(action)
        try:
            await query.message.edit_text(text + '\n\nSend `/storage` again to see the new sizes.')
        except MessageNotModified:
            pass
    except Exception as exc:  # never leave the tap unanswered and silent
        logger.exception('storage action %s failed', query.data)
        await query.answer(f'Failed: {str(exc)[:150]}', show_alert=True)
