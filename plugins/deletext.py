"""`/deletext` — connect to one cluster with a URL and drop its text indexes.

The URL is asked for in the chat, so a cluster the bot is not configured with can
be cleaned too: the connection string sees every database on it. One button
deletes the text indexes, and the message shows which database is being worked on
and how much space has been freed so far.
"""

import asyncio
import logging

from pyrogram import Client, enums, filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database import migrate, storage
from database.mongo_clients import mongo_client
from info import ADMINS
from plugins.admin_guard import reports_errors
from utils import temp

logger = logging.getLogger(__name__)

WAIT = 'DELETEXT_WAIT'      # admins who have to send a URL next
DONE = 'DELETEXT_SEEN'      # message ids already read as a URL for /deletext


def _size(value):
    return storage.size(value)


def _host(uri):
    return migrate.mask_uri(uri)


def _waiting():
    if not hasattr(temp, WAIT):
        setattr(temp, WAIT, set())
    return getattr(temp, WAIT)


def _seen():
    if not hasattr(temp, DONE):
        setattr(temp, DONE, set())
    return getattr(temp, DONE)


def _waiting_for_url(_, __, message):
    """Only a `mongodb://…` message from an admin who asked for /deletext."""
    if not message.text or not message.from_user:
        return False
    return (message.from_user.id in _waiting()
            and bool(migrate.parse_uris(message.text)))


WAITING = filters.create(_waiting_for_url, 'DeletextWaitingForUrl')


def _uris():
    """The connection string behind each panel, so the button can use it again."""
    if not hasattr(temp, 'DELETEXT_URIS'):
        temp.DELETEXT_URIS = {}
    return temp.DELETEXT_URIS


def _lines(rows):
    lines = []
    for position, row in enumerate(rows, 1):
        label = f'#{position}'
        if row.get('error'):
            lines.append(f'{label} <code>{row["name"]}</code> — ⚠️ {row["error"]}')
            continue
        used = int(row.get('used') or 0)
        cap = int(row.get('cap') or 0)
        parts = []
        if row.get('files'):
            parts.append(f'{int(row["files"]):,} files')
        if used:
            parts.append(f'{_size(used)} used')
        if cap:
            if used / cap >= 0.9:
                parts.append(f'⚠️ {used / cap:.0%} full')
            else:
                parts.append(f'{_size(max(cap - used, 0))} free')
        line = f'{label} <code>{row["name"]}</code> — ' + (' · '.join(parts) or 'empty')
        if row['text']:
            names = ', '.join(f'{item["index"]} ({_size(item["bytes"])})'
                              for item in row['text'])
            line += f'\n      🧹 {names}'
        else:
            line += ' · no text index'
        lines.append(line)
    return lines


def _found(rows):
    return [item for row in rows for item in (row.get('text') or [])]


def _summary(rows, uri):
    total = sum(int(row.get('freed') or 0) for row in rows)
    found = _found(rows)
    text = f'🔌 <code>{_host(uri)}</code>\n{len(rows)} database(s)\n\n' + '\n'.join(_lines(rows))
    if not found:
        return text + '\n\n✅ No text index on this cluster — nothing to delete.'
    text += (f'\n\n🧹 {len(found)} text index(es) · about {_size(total)}'
             '\nDeleting them does not touch a single document: an index is rebuilt '
             'from the documents whenever it is asked for.')
    return text


def _keyboard(rows):
    if not _found(rows):
        return None
    return InlineKeyboardMarkup([[
        InlineKeyboardButton('🧹 Delete the text indexes', callback_data='deltext:drop'),
    ]])


async def _edit(message, text, markup=None):
    try:
        return await message.edit_text(text, reply_markup=markup,
                                       parse_mode=enums.ParseMode.HTML,
                                       disable_web_page_preview=True)
    except MessageNotModified:
        return None


async def _scan(message, uri):
    client = mongo_client(uri)
    status = await message.reply_text(f'🔌 Connecting to <code>{_host(uri)}</code>…',
                                      parse_mode=enums.ParseMode.HTML,
                                      disable_web_page_preview=True)
    try:
        rows = await storage.scan_cluster(client)
    except Exception as exc:
        logger.exception('/deletext could not scan the cluster')
        return await _edit(status, f'❌ Could not connect: {str(exc)[:120]}')
    logger.info('/deletext found %s text index(es) on %s', len(_found(rows)), _host(uri))
    _uris()[(status.chat.id, status.id)] = uri
    await _edit(status, _summary(rows, uri), _keyboard(rows))


@Client.on_message(filters.command('deletext') & filters.private & filters.user(ADMINS))
@reports_errors('/deletext')
async def deletext_cmd(client, message):
    uris = migrate.parse_uris(' '.join(message.command[1:]))
    if not uris:
        _waiting().add(message.from_user.id)
        return await message.reply_text(
            '🔌 Send the connection string of the cluster — <code>mongodb+srv://…</code>'
            ' — and I list every database on it with the text index it holds.',
            parse_mode=enums.ParseMode.HTML, disable_web_page_preview=True)
    _seen().add(message.id)
    await _scan(message, uris[0])


@Client.on_message(filters.private & filters.user(ADMINS) & WAITING)
async def catch_url(client, message):
    """The URL for a `/deletext` that is waiting for one.

    The filter is narrow on purpose: a handler that matches every private message
    would swallow the other commands, because the dispatcher stops at the first
    handler that matches.
    """
    uris = migrate.parse_uris(message.text)
    if not uris:
        return
    _waiting().discard(message.from_user.id)
    _seen().add(message.id)          # /migrate must not also read it as a new database
    await _scan(message, uris[0])


@Client.on_callback_query(filters.regex(r'^deltext:drop$'))
async def drop_callback(client, query):
    if not query.from_user or query.from_user.id not in ADMINS:
        return await query.answer('Admins only.', show_alert=True)
    uri = _uris().get((query.message.chat.id, query.message.id))
    if not uri:
        return await query.answer('Send /deletext again.', show_alert=True)
    await query.answer('Deleting…')
    status = await query.message.edit_text('🧹 <b>Deleting the text indexes…</b>',
                                           parse_mode=enums.ParseMode.HTML)
    mongo = mongo_client(uri)
    step = {'done': 0, 'freed': 0, 'total': 0, 'where': ''}
    watcher = None

    def progress(row, item, freed):
        step['done'] += 1
        step['freed'] = freed
        step['where'] = f'{row["name"]}.{item["index"]}'

    async def watch():
        while True:
            await asyncio.sleep(3)
            await _edit(status, f'🧹 <b>Deleting…</b> {step["done"]}/{step["total"]}'
                                f' · {_size(step["freed"])} freed'
                                f'{chr(10) + step["where"] if step["where"] else ""}')

    try:
        rows = await storage.scan_cluster(mongo)
        step['total'] = len(_found(rows))
        watcher = asyncio.create_task(watch())
        result = await storage.drop_text_indexes_in(mongo, rows, progress)
    except Exception as exc:
        logger.exception('/deletext could not drop the indexes')
        if watcher:
            watcher.cancel()
        return await _edit(status, f'❌ Stopped: {str(exc)[:120]}')
    if watcher:
        watcher.cancel()
    done = len(result['dropped'])
    text = (f'✅ Deleted <b>{done}</b> of {step["total"]} text index(es) — '
            f'{_size(result["freed"])} freed on <code>{_host(uri)}</code>.')
    if result['errors']:
        text += '\n\n⚠️ ' + '\n⚠️ '.join(result['errors'][:5])
    text += '\n\nEvery document is untouched.'
    await _edit(status, text)
