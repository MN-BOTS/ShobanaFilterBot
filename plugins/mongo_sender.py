"""Admin-confirmed, throttled catalog-to-channel distribution."""
import asyncio
from dataclasses import dataclass, field
import logging
import secrets
import time

from pyrogram import Client, enums, filters
from pyrogram.errors import FloodWait
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from database.catalog_duplicates import collection_ids, primary_collections
from database.catalog_stream import iter_unique_catalog
from database.ia_filterdb import mongo_maintenance_collections
from info import ADMINS

logger = logging.getLogger(__name__)
_admins = filters.user(ADMINS)
_job = None
_task = None
_SEND_INTERVAL = 1.2


@dataclass
class SendJob:
    owner: int
    token: str
    targets: tuple  # (chat ID, optional successful-send limit)
    limit: int | None  # total attempted files
    created: float = field(default_factory=time.monotonic)
    phase: str = 'awaiting confirmation'
    attempted: int = 0
    sent: int = 0
    failed: int = 0
    counts: dict = field(default_factory=dict)
    errors: str = ''
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    last_id: str = ''
    position: int = 0
    identities: tuple = ()


def _parse(command):
    targets = []
    total = None
    args = iter(command[1:])
    for arg in args:
        if arg == '--limit':
            value = next(args, None)
            if total is not None or not value or not value.isdecimal() or int(value) < 1:
                raise ValueError('Give --limit once with a positive number.')
            total = int(value)
            continue
        chat, sep, limit = arg.partition(':')
        if not chat.startswith('-100') or not chat[1:].isdigit() or (sep and (not limit.isdecimal() or int(limit) < 1)):
            raise ValueError('Use numeric channel IDs like -1001234567890 or -1001234567890:100.')
        target = int(chat)
        if any(previous == target for previous, _ in targets):
            raise ValueError('Each destination must be listed only once.')
        targets.append((target, int(limit) if sep else None))
    if not targets or len(targets) > 10:
        raise ValueError('Provide between 1 and 10 channel IDs.')
    return tuple(targets), total


def _controls(job, *, confirm=False, stop=False):
    row = [InlineKeyboardButton('Status', callback_data=f'mongo:status:{job.token}')]
    if confirm:
        row.extend([InlineKeyboardButton('Start sending', callback_data=f'mongo:start:{job.token}'),
                    InlineKeyboardButton('Cancel', callback_data=f'mongo:cancel:{job.token}')])
    if stop:
        row.append(InlineKeyboardButton('Stop', callback_data=f'mongo:stop:{job.token}'))
    return InlineKeyboardMarkup([row])


def _stats(job):
    per_channel = '\n'.join(f'{chat}: {job.counts.get(chat, 0)} sent' + (f' / {limit}' if limit else '')
                            for chat, limit in job.targets)
    return (f'State: {job.phase}\nFiles attempted: {job.attempted}'
            f'{" / " + str(job.limit) if job.limit else ""}\nSent: {job.sent}\nFailed: {job.failed}\n'
            f'Elapsed: {int(time.monotonic() - job.created)}s\n{per_channel}'
            + (f'\nNote: {job.errors}' if job.errors else '')
            + '\nProgress is saved after each attempt. After a restart use /mongo resume; a crash may repost the last file.')


def _checkpoint_collection():
    collections = mongo_maintenance_collections()
    return collections[0].database['mongo_send_jobs']


async def _save_checkpoint(job):
    doc = {
        'owner': job.owner, 'targets': [[chat, limit] for chat, limit in job.targets],
        'limit': job.limit, 'phase': job.phase, 'attempted': job.attempted,
        'sent': job.sent, 'failed': job.failed,
        'counts': {str(k): v for k, v in job.counts.items()},
        'last_id': job.last_id, 'position': job.position,
        'identities': list(job.identities),
    }
    await _checkpoint_collection().update_one({'_id': 'active'}, {'$set': doc}, upsert=True)


def _restore(doc):
    job = SendJob(doc['owner'], secrets.token_urlsafe(8),
                  tuple((int(chat), limit) for chat, limit in doc['targets']), doc.get('limit'))
    job.attempted = doc.get('attempted', 0)
    job.sent = doc.get('sent', 0)
    job.failed = doc.get('failed', 0)
    job.counts = {int(k): v for k, v in doc.get('counts', {}).items()}
    job.last_id = doc.get('last_id', '')
    job.position = doc.get('position', 0)
    job.identities = tuple(doc.get('identities', ()))
    return job


@Client.on_message(filters.command('mongo') & filters.private & filters.incoming & _admins)
async def start_mongo_send(client, message):
    global _job
    if _job and (_job.phase in ('running', 'stopping') or
                 (_job.phase == 'awaiting confirmation' and time.monotonic() - _job.created < 600)):
        return await message.reply_text('A /mongo job or preview is already active.', reply_markup=_controls(_job, stop=_job.phase == 'running'))
    if not mongo_maintenance_collections():
        return await message.reply_text('/mongo requires a MongoDB catalog.')
    try:
        checkpoint = await _checkpoint_collection().find_one({'_id': 'active'})
    except Exception:
        logger.exception('Could not load /mongo checkpoint')
        return await message.reply_text('Could not read the /mongo checkpoint. Check the database and logs.')
    if checkpoint and checkpoint.get('phase') != 'complete':
        if checkpoint.get('owner') != message.from_user.id:
            return await message.reply_text('Another admin owns an unfinished /mongo job. Ask that admin to resume or discard it.')
        if message.command[1:] == ['discard']:
            await _checkpoint_collection().delete_one({'_id': 'active'})
            return await message.reply_text('Saved /mongo progress discarded. Previously sent posts were not deleted.')
        if message.command[1:] != ['resume']:
            return await message.reply_text('An unfinished /mongo checkpoint exists. Use /mongo resume or /mongo discard first.')
        _job = _restore(checkpoint)
        label = 'Resume preview: the last sent file might be reposted if a crash interrupted checkpoint saving.'
    else:
        if message.command[1:] in (['resume'], ['discard']):
            return await message.reply_text('There is no unfinished /mongo checkpoint to resume or discard.')
        try:
            targets, limit = _parse(message.command)
        except ValueError as error:
            return await message.reply_text(f'{error}\nExample: /mongo -1001234567890:100 -1009876543210:50 --limit 150')
        _job = SendJob(message.from_user.id, secrets.token_urlsafe(8), targets, limit)
        label = 'Preview: files are sent once each, taking turns between channels; no existing channel posts are deleted.'
    return await message.reply_text(
        label + ' The bot must be an admin able to post to every destination.\n' + _stats(_job) +
        '\nConfirm within 10 minutes. Sending may be slow due to Telegram limits.', reply_markup=_controls(_job, confirm=True))


async def _wait(job, seconds):
    try:
        await asyncio.wait_for(job.stop.wait(), timeout=seconds)
    except asyncio.TimeoutError:
        return


async def _send(client, message, job):
    try:
        collections = primary_collections(mongo_maintenance_collections())
        identities = await collection_ids(collections)
        if job.identities and job.identities != identities:
            raise ValueError('Catalog collections changed since the checkpoint; do not resume this job.')
        job.identities = identities
        await _save_checkpoint(job)
        consecutive_errors = 0
        async for row in iter_unique_catalog(collections, after=job.last_id):
            if job.stop.is_set() or (job.limit is not None and job.attempted >= job.limit):
                break
            previous_position = job.position
            for _ in job.targets:
                chat, quota = job.targets[job.position % len(job.targets)]
                job.position += 1
                if quota is None or job.counts.get(chat, 0) < quota:
                    break
            else:
                break
            job.attempted += 1
            resolved = False
            while not job.stop.is_set():
                try:
                    await client.send_cached_media(chat, row['_id'], caption=(row.get('file_name') or '')[:1024],
                                                   parse_mode=enums.ParseMode.DISABLED)
                    job.sent += 1
                    job.counts[chat] = job.counts.get(chat, 0) + 1
                    consecutive_errors = 0
                    resolved = True
                    break
                except FloodWait as error:
                    job.errors = f'Telegram rate limit: waiting {error.value} seconds.'
                    await _wait(job, max(1, int(error.value)))
                    job.errors = ''
                except Exception:
                    logger.exception('Could not send catalog file to destination %s', chat)
                    job.failed += 1
                    resolved = True
                    consecutive_errors += 1
                    if consecutive_errors >= 5:
                        job.errors = 'Five consecutive sends failed. Check bot permissions, file IDs and logs.'
                        job.stop.set()
                    break
            if resolved:
                job.last_id = row['_id']
            else:
                job.attempted -= 1  # Interrupted during a flood wait: retry on resume.
                job.position = previous_position
            await _save_checkpoint(job)
            await _wait(job, _SEND_INTERVAL)
        job.phase = 'stopped' if job.stop.is_set() else 'complete'
        await _save_checkpoint(job)
    except Exception as error:
        logger.exception('/mongo job failed')
        job.phase = 'failed'
        job.errors = str(error) if isinstance(error, ValueError) else 'Database or Telegram error; see service logs. Resume may repost the last file.'
        # Do not overwrite the last durable checkpoint after an uncertain write.
    try:
        await message.edit_text(_stats(job), reply_markup=_controls(job))
    except Exception:
        logger.exception('Could not report /mongo completion')


async def handle_mongo_callback(client, query):
    global _task
    parts = query.data.split(':', 2)
    job = _job
    if (len(parts) != 3 or parts[1] not in ('start', 'cancel', 'status', 'stop') or not job
            or not query.message or query.message.chat.type != enums.ChatType.PRIVATE
            or not query.from_user or query.from_user.id != job.owner
            or not await _admins(client, query) or parts[2] != job.token):
        return await query.answer('This /mongo job is not available to you.', show_alert=True)
    action = parts[1]
    if action == 'status':
        await query.answer()
        return await query.message.reply_text(_stats(job), reply_markup=_controls(job, stop=job.phase == 'running'))
    if action == 'stop':
        if job.phase == 'running':
            job.phase = 'stopping'
            job.stop.set()
        return await query.answer('Stop requested.', show_alert=True)
    if job.phase != 'awaiting confirmation' or time.monotonic() - job.created >= 600:
        return await query.answer('Preview expired or already used. Run /mongo again.', show_alert=True)
    if action == 'cancel':
        job.phase = 'canceled'
        await query.answer('Canceled.')
        return await query.message.edit_text('Sending canceled; no files were sent.')
    job.phase = 'running'  # Consume confirmation before awaiting.
    try:
        await query.answer('Sending started.')
        await query.message.edit_text(_stats(job), reply_markup=_controls(job, stop=True))
    finally:
        _task = asyncio.create_task(_send(client, query.message, job))
