"""`/migrate` — move the bot to new databases, from one screen.

Three steps, no menus:

1. send the new connection strings in this chat (one per line),
2. tap **Copy all files** — the new databases fill one after another,
3. tap **Use #N** — the bot's own data (users, chats, filters, fsub, settings)
   is copied into the database that should become ``DATABASE_URI``.

Nothing is deleted from an old database here: the URLs are swapped in the
environment and the old clusters are emptied by the owner.
"""

import asyncio
import logging

from pyrogram import Client, enums, filters
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database import migrate, state_copy
from database.ia_filterdb import (
    add_shard, index_new_shard, invalidate_search_cache, mongo_collections,
    remove_shard, staging_collections, staging_entries,
)
from database.users_chats_db import db
from info import ADMINS, COLLECTION_NAME
from plugins.admin_guard import reports_errors
from utils import temp

logger = logging.getLogger(__name__)

CAP_BYTES = migrate.CAP_BYTES
BATCH = 500
_job = {'running': False, 'stop': None, 'done': 0, 'total': 0, 'label': '',
        'position': {}, 'pointer': 0}


def _label(position):
    return f'#{position}'


def _keyboard(staging):
    """Only the buttons that can do something right now."""
    if _job['running']:
        return InlineKeyboardMarkup([[
            InlineKeyboardButton('📊 Progress', callback_data='mig:progress'),
            InlineKeyboardButton('🛑 Stop', callback_data='mig:stop'),
        ]])
    buttons = []
    pending = [row for row in staging if not row['copied']]
    if pending and _job.get('total') and not _job.get('finished'):
        buttons.append([InlineKeyboardButton(
            f'▶️ Continue ({_job["done"]:,} of {_job["total"]:,})',
            callback_data='mig:resume')])
    if pending:
        buttons.append([InlineKeyboardButton('📥 Copy all files', callback_data='mig:files')])
    if _job.get('total') and not _job.get('finished'):
        buttons.append([InlineKeyboardButton('🗑 Forget the saved position',
                                             callback_data='mig:forget')])
    if not pending and staging:
        for row in staging:
            if not row['bot_data']:
                buttons.append([InlineKeyboardButton(
                    f'📦 Use {_label(row["label"])}',
                    callback_data=f'mig:bot:{row["label"]}')])
    for row in staging:
        if not (row.get('files') or 0):
            buttons.append([InlineKeyboardButton(
                f'🗑 Remove {_label(row["label"])}',
                callback_data=f'mig:drop:{row["label"]}')])
    return InlineKeyboardMarkup(buttons) if buttons else None


async def _gather():
    """Every database, with the copy marks checked against the file counts.

    The marks live in memory with the target list: the list itself is never
    written to the bot's database. Only a copy in progress is remembered (its
    position and the two URLs it is writing to), so a restart can continue it; that
    record is deleted the moment the copy finishes.
    """
    serving = mongo_collections()
    rows = await migrate.plan(list(serving) + list(staging_collections()), CAP_BYTES)
    staging = rows[len(serving):]
    entries = staging_entries()
    total = sum(int(row.get('files') or 0) for row in rows[:len(serving)])
    for position, row in enumerate(staging):
        entry = entries[position] if position < len(entries) else {}
        row['copied'] = bool(entry.get('files'))
        row['bot_data'] = bool(entry.get('bot_data'))
        if row['copied'] and not migrate.looks_copied(row.get('files'), total):
            # a cluster replaced behind the same URL, or emptied after the copy:
            # the database is a target again, not a finished copy
            row['copied'] = False
            entry['files'] = False
            logger.warning('Copy mark cleared for %s: %s files', _label(row['label']),
                           row.get('files'))
    return rows, staging


async def _screen():
    rows, staging = await _gather()
    serving = len(rows) - len(staging)
    text = migrate.render(rows, CAP_BYTES, serving=serving)
    if not staging:
        return text + ('\n\n📥 Send the connection string of a new database in this chat — '
                       'one per line for several. Nothing is copied or deleted until you '
                       'tap the button.'), staging
    pending = [row for row in staging if not row['copied']]
    if pending:
        plan = migrate.fill_steps([row for row in rows[:serving] if not row['fatal']],
                                  [row for row in pending if not row['fatal']])
        if not any((row.get('files') or 0) for row in staging):
            text += ('\n\n📥 <b>Copy all files</b> fills the new databases in turns, '
                     f'{migrate.CHUNK:,} files at a time, so they fill together. The old '
                     'ones are only read.')
        if plan['copied']:
            text += f'\n{plan["copied"]:,} files fit in {", ".join(_label(row["label"]) for row in pending)}.'
        if plan['left_over']:
            text += (f'\n⚠️ {plan["left_over"]:,} files will not fit — send another '
                     'connection string before starting.')
    else:
        done = ', '.join(_label(row['label']) for row in staging)
        text += (f'\n\n✅ <b>Files copied</b> — {done} hold the catalog.\n'
                 'Now pick the database that should hold the bot\'s own data (users, '
                 'chats, filters, fsub, settings). It becomes <code>DATABASE_URI</code>.')
    if _job['running']:
        text += (f'\n\n▶️ Copying {_job["label"]} — {_job["done"]:,} of '
                 f'{_job["total"]:,} files. Tap 📊 Progress for the count, it is not '
                 'editing this message (Telegram flood limits).')
    used = next((row for row in staging if row['bot_data']), None)
    if used:
        text += (f'\n\n📦 The bot\'s data is on {_label(used["label"])}. Set '
                 '<code>DATABASE_URI</code> to that cluster in Koyeb, redeploy, then empty '
                 'the old clusters yourself.')
    return text, staging


async def _edit(message, text, markup=None):
    try:
        return await message.edit_text(text, reply_markup=markup,
                                       parse_mode=enums.ParseMode.HTML,
                                       disable_web_page_preview=True)
    except MessageNotModified:
        return None


async def _panel(message):
    text, staging = await _screen()
    await _edit(message, text, _keyboard(staging))


@Client.on_message(filters.command('migrate') & filters.private & filters.user(ADMINS))
@reports_errors('/migrate')
async def migrate_cmd(client, message):
    if message.command[1:] and message.command[1].lower() == 'stop':
        if _job['stop']:
            _job['stop'].set()
            return await message.reply_text('Stopping after this batch…')
        return await message.reply_text('Nothing is running.')
    await _restore_job()
    text, staging = await _screen()
    await message.reply_text(text, reply_markup=_keyboard(staging),
                             parse_mode=enums.ParseMode.HTML,
                             disable_web_page_preview=True)


def _is_connection_string(_, __, message):
    """Only messages that actually carry a ``mongodb://`` URL, from an admin."""
    if _job['running'] or not message.text or not message.from_user:
        return False
    if message.id in getattr(temp, 'DELETEXT_SEEN', ()):
        return False  # that string was the cluster URL for /deletext
    return bool(migrate.parse_uris(message.text))


CONNECTION_STRING = filters.create(_is_connection_string, 'ConnectionString')


@Client.on_message(filters.private & filters.user(ADMINS) & CONNECTION_STRING)
async def catch_connection_string(client, message):
    """Any ``mongodb://`` string an admin sends in private is a new database."""
    if _job['running'] or not message.text:
        return
    uris = migrate.parse_uris(message.text)
    if not uris:
        return
    added, known, failed = [], [], []
    for uri in uris:
        collection = add_shard(uri)
        if collection is None:
            known.append(migrate.mask_uri(uri))
            continue
        try:
            await collection.database.command('ping')
        except Exception as exc:
            remove_shard(len(staging_collections()))
            failed.append(f'{migrate.mask_uri(uri)} — {str(exc)[:50]}')
            continue
        added.append(collection)
    if added:
        for collection in added:
            asyncio.create_task(_index(collection))
        await message.reply_text(f'✅ Added {len(added)} database(s) — send /migrate.')
    elif known:
        await message.reply_text('Those databases are already in the list.')
    if failed:
        await message.reply_text('❌ Could not connect:\n' + '\n'.join(failed))


async def _save_job():
    """Remember the position of a running copy, so a restart continues it."""
    if not _job.get('total'):
        return
    try:
        await db.set_copy_job({
            'targets': [{'uri': entry['uri'], 'db_name': entry['db_name']}
                        for entry in staging_entries()],
            'position': dict(_job['position']),
            'pointer': _job['pointer'],
            'done': _job['done'],
            'total': _job['total'],
        })
    except Exception:
        logger.exception('Could not save the copy position')


async def _restore_job():
    """Re-attach the databases of an unfinished copy and where it stopped."""
    if _job['running'] or staging_entries():
        return None
    try:
        job = await db.get_copy_job()
    except Exception:
        logger.exception('Could not read the copy position')
        return None
    if not job or not job.get('targets'):
        return None
    for entry in job['targets']:
        add_shard(entry.get('uri'), entry.get('db_name'))
    _job.update(position=dict(job.get('position') or {}),
                pointer=int(job.get('pointer') or 0),
                done=int(job.get('done') or 0),
                total=int(job.get('total') or 0))
    logger.info('Unfinished /migrate copy restored: %s of %s files',
                _job['done'], _job['total'])
    return job


async def _forget_job():
    _job.update(position={}, pointer=0, done=0, total=0)
    try:
        await db.clear_copy_job()
    except Exception:
        logger.exception('Could not clear the copy position')


async def _index(collection):
    """Indexes in the background: the database is usable before they are done."""
    try:
        await index_new_shard(collection)
    except Exception:
        logger.exception('Could not index a newly added database')


async def _copy_files(client, query, resume=False):
    """Copy the catalog in turns, remembering where it stopped."""
    if _job['running']:
        return await query.answer('A copy is already running.', show_alert=True)
    if not resume:
        await _forget_job()
    serving = mongo_collections()
    staged = staging_collections()
    rows = await migrate.plan(list(serving) + list(staged), CAP_BYTES)
    sources = [row for row in rows[:len(serving)] if not row['fatal'] and row['files']]
    targets = [row for row in rows[len(serving):] if not row['fatal']]
    if resume:
        for row in sources:
            state = _job['position'].get(str(row['label']))
            if state:
                row['files'] = int(state.get('remaining') or 0)
        sources = [row for row in sources if row['files'] > 0]
    plan = migrate.fill_steps(sources, targets, pointer=_job['pointer'])
    if not plan['steps']:
        return await query.answer('The new databases have no free space left.',
                                  show_alert=True)
    collections = list(serving) + list(staged)
    stop = asyncio.Event()
    if resume:
        _job.update(running=True, stop=stop, label='starting…')
    else:
        _job.update(running=True, stop=stop, done=0, total=plan['copied'],
                    label='starting…')
    await query.answer('Copying…')
    _text, staging_now = await _screen()
    status = await _edit(query.message, _progress_text(), _keyboard(staging_now))
    if status is None:
        status = query.message
    current = {'moved': 0}
    position = {int(key): dict(value) for key, value in _job['position'].items()}
    remaining = {int(row['label']): int(row['files'] or 0) for row in sources}
    order = []
    for step in plan['steps']:
        if step['target'] not in order:
            order.append(step['target'])

    def report(state):
        current['moved'] = state.get('moved') or 0

    try:
        for step in plan['steps']:
            _job['label'] = f'#{step["source"]} → #{step["target"]}'
            source_state = position.setdefault(
                int(step['source']),
                {'after': None, 'remaining': remaining.get(int(step['source']), 0)})
            result = await migrate.move(
                collections[step['source'] - 1], collections[step['target'] - 1],
                batch=BATCH, limit=step['take'], stop=stop, progress=report,
                after=source_state.get('after'))
            source_state['after'] = result['last_id']
            source_state['remaining'] = max(int(source_state.get('remaining') or 0)
                                            - step['take'], 0)
            _job['done'] += result['moved']
            _job['position'] = {str(key): value for key, value in position.items()}
            _job['pointer'] = ((order.index(step['target']) + 1) % len(order)
                               if order else 0)
            await _save_job()
            if result['stopped']:
                break
    except Exception as exc:
        logger.exception('Catalog copy failed')
        _job.update(running=False, stop=None)
        return await _edit(status, f'❌ Copy stopped after {_job["done"]:,} files: {exc}'
                                   '\nSend /migrate to continue.')
    _job.update(running=False, stop=None)
    rows = await migrate.plan(list(serving) + list(staged), CAP_BYTES)
    total = sum(int(row.get('files') or 0) for row in rows[:len(serving)])
    entries = staging_entries()
    for index, row in enumerate(rows[len(serving):]):
        if index < len(entries) and migrate.looks_copied(row.get('files'), total):
            entries[index]['files'] = True
    invalidate_search_cache()
    _job['finished'] = all(entry['files'] for entry in entries)
    if _job['finished']:
        await _forget_job()
    await _panel(status)


def _progress_text():
    if _job['running']:
        return (f'📥 <b>Copying…</b> {_job["label"]}\n'
                f'{_job["done"]:,} of {_job["total"]:,} files')
    return '📥 <b>Copying…</b>'


async def _copy_bot_data(client, query, label):
    if _job['running']:
        return await query.answer('A copy is already running.', show_alert=True)
    if not getattr(db, 'use_mongo', False):
        return await query.answer('This works with MongoDB only.', show_alert=True)
    collections = list(mongo_collections()) + list(staging_collections())
    if not 1 <= label <= len(collections):
        return await query.answer('That database is gone.', show_alert=True)
    target = collections[label - 1].database
    stop = asyncio.Event()
    _job.update(running=True, stop=stop, text=f'Copying the bot data into #{label}…')
    await query.answer('Copying…')
    status = await _edit(query.message, '📦 <b>Copying the bot\'s data…</b>') or query.message
    current = {'name': '', 'copied': 0}

    def report(name, copied, duplicates):
        current.update(name=name, copied=copied)

    task = asyncio.create_task(state_copy.copy_database(
        db.db, target, skip={COLLECTION_NAME}, stop=stop, progress=report))
    try:
        while not task.done():
            await asyncio.sleep(3)
            await _edit(status, f'📦 <b>{current["name"]}</b> · {current["copied"]:,} documents')
        result = await task
    except Exception as exc:
        logger.exception('Could not copy the bot data')
        _job.update(running=False, stop=None)
        return await _edit(status, f'❌ Copy stopped: {exc}')
    _job.update(running=False, stop=None)
    entries = staging_entries()
    slot = label - len(mongo_collections()) - 1
    if 0 <= slot < len(entries):
        for entry in entries:
            entry['bot_data'] = False
        entries[slot]['bot_data'] = True
    failed = [name for name, entry in result.items() if entry.get('error')]
    text, staging = await _screen()
    if failed:
        text += f'\n\n⚠️ Not copied: {", ".join(failed)} — tap the button again.'
    await _edit(status, text, _keyboard(staging))


@Client.on_callback_query(filters.regex(r'^mig:'))
async def migrate_callback(client, query):
    if not query.from_user or query.from_user.id not in ADMINS:
        return await query.answer('Admins only.', show_alert=True)
    await _restore_job()
    parts = query.data.split(':')
    action = parts[1]

    if action == 'stop':
        if not _job['stop']:
            return await query.answer('Nothing is running.', show_alert=True)
        _job['stop'].set()
        return await query.answer('Stopping after this batch…')

    if action == 'files':
        _job['finished'] = False
        return await _copy_files(client, query)

    if action == 'resume':
        return await _copy_files(client, query, resume=True)

    if action == 'forget':
        await _forget_job()
        await query.answer('The saved position is gone; the next copy starts fresh.')
        return await _panel(query.message)

    if action == 'progress':
        if not _job['running']:
            return await query.answer('Nothing is running.', show_alert=True)
        return await query.answer(
            f'{_job["done"]:,} of {_job["total"]:,} files\n{_job["label"]}',
            show_alert=True)

    if action == 'bot' and len(parts) == 3:
        return await _copy_bot_data(client, query, int(parts[2]))

    if action == 'drop' and len(parts) == 3:
        index = int(parts[2])
        total = len(mongo_collections()) + len(staging_collections())
        if not 1 <= index <= total:
            return await query.answer('That database is not a copy target.', show_alert=True)
        position = index - len(mongo_collections())
        remove_shard(position)
        invalidate_search_cache()
        await query.answer(f'Removed #{index} — its data is untouched.')
        return await _panel(query.message)

    await query.answer()
    await _panel(query.message)
