"""Copy the catalog into new databases, from the bot's admin screen.

Free-tier life: the clusters were created in the wrong region, or one has room
another lacks, and there is no shell. The bot does the copy itself — batched and
resumable. It never deletes from a source: the old clusters are emptied by the
owner once the new URLs are in the environment.
"""

import logging
import re

from pymongo.errors import BulkWriteError, PyMongoError

LOGGER = logging.getLogger(__name__)

CAP_BYTES = 536870912  # one Atlas free cluster: 512 MB
DEFAULT_BATCH = 500
MIN_BATCH = 50
MAX_BATCH = 5000
_SAFETY = 0.85        # fill a target to 85 % of its free space, not 100 %
CHUNK = 1000          # files per database per turn

_URI = re.compile(r'^mongodb(\+srv)?://', re.IGNORECASE)


def is_uri(text):
    return bool(_URI.match((text or '').strip()))


def parse_uris(text):
    """Every connection string in a message, one per line or space separated."""
    found = []
    for token in re.split(r'[\s,]+', (text or '').strip()):
        if is_uri(token) and token not in found:
            found.append(token)
    return found


def mask_uri(uri):
    """``mongodb+srv://user:pass@cluster.mongodb.net`` → host only."""
    text = (uri or '').strip()
    if '@' not in text:
        return text.split('?')[0][:40]
    host = text.split('@', 1)[1]
    return host.split('?')[0].split('/')[0]


def size(value):
    if value is None:
        return '?'
    for unit, factor in (('GB', 1024 ** 3), ('MB', 1024 ** 2)):
        if value >= factor:
            return (f'{value / factor:.2f} GB' if unit == 'GB'
                    else f'{value / factor:.0f} MB')
    return f'{int(value)} B'


async def plan(collections, cap_bytes=CAP_BYTES, timeout=15):
    """Files, used and free space for every database.

    A database that is over its quota can stop answering, so every call has a
    deadline: one silent database must not hide the others.
    """
    import asyncio

    rows = []
    for position, col in enumerate(collections, 1):
        row = {'label': position, 'files': None, 'used': None, 'free': None,
               'error': '', 'fatal': False}
        try:
            stats = await asyncio.wait_for(
                col.database.command('collStats', col.name), timeout)
            used = (stats.get('size') or 0) + sum((stats.get('indexSizes') or {}).values())
            row['files'] = stats.get('count')
            row['used'] = used
            row['free'] = max(cap_bytes - used, 0)
        except asyncio.TimeoutError:
            row['error'] = f'did not answer in {timeout}s'
            row['fatal'] = True
        except PyMongoError as exc:
            row['error'] = str(exc)[:60]
            row['fatal'] = True
        rows.append(row)
    return rows


async def move(source, target, batch=DEFAULT_BATCH, limit=None, stop=None,
               progress=None, after=None):
    """Copy ``source`` → ``target`` batch by batch, leaving the source untouched.

    ``_id`` (the file id) is preserved, so a document is never rewritten and
    running the same copy twice only counts the files that are already there —
    an interrupted copy simply continues. ``after`` resumes past the last ``_id``
    of a previous run into the same target.
    """
    batch = max(1, min(int(batch or DEFAULT_BATCH), MAX_BATCH))
    moved = duplicates = 0
    stopped = False
    last_id = after
    while True:
        if stop is not None and stop.is_set():
            stopped = True
            break
        if limit and moved >= limit:
            break
        size_ = batch if not limit else min(batch, limit - moved)
        query = {} if last_id is None else {'_id': {'$gt': last_id}}
        docs = await source.find(query).sort('_id', 1).limit(size_).to_list(length=size_)
        if not docs:
            break
        last_id = docs[-1]['_id']
        already = 0
        try:
            await target.insert_many(docs, ordered=False)
        except BulkWriteError as exc:
            errors = (exc.details or {}).get('writeErrors') or []
            if not errors or any(error.get('code') != 11000 for error in errors):
                raise
            already = len(errors)
        duplicates += already
        moved += len(docs) - already
        if progress:
            progress({'moved': moved, 'duplicates': duplicates})
    return {'moved': moved, 'duplicates': duplicates, 'stopped': stopped,
            'last_id': last_id}


def fill_steps(sources, targets, safety=_SAFETY, chunk=CHUNK, pointer=0):
    """Every file of the old databases, in turns across the new ones.

    A round takes ``chunk`` files from the current source and drops them on the
    first new database, then the next ``chunk`` on the second, and so on, wrapping
    around — so all the new databases fill together instead of one after another.
    A database that runs out of room is skipped from then on, and the files that
    do not fit anywhere are reported instead of failing halfway.
    """
    total_files = sum(int(row.get('files') or 0) for row in sources)
    total_used = sum(row.get('used') or 0 for row in sources)
    average = (total_used / total_files) if total_files else 0
    slots = []
    for row in targets:
        if row.get('error') or not row.get('free') or not average:
            continue
        slots.append({'label': row['label'],
                      'left': int((row['free'] * safety) / average)})
    queue = [{'label': row['label'], 'left': int(row.get('files') or 0)}
             for row in sources if not row.get('error')]
    steps, chunk = [], max(1, int(chunk or CHUNK))
    if slots:
        # a resumed copy continues the rotation where it stopped
        pointer = int(pointer or 0) % len(slots)
        slots = slots[pointer:] + slots[:pointer]
    while slots and queue:
        turn = False
        for slot in slots:
            while queue and queue[0]['left'] <= 0:
                queue.pop(0)
            if not queue:
                break
            take = min(chunk, queue[0]['left'], slot['left'])
            if take <= 0:
                continue
            steps.append({'source': queue[0]['label'], 'target': slot['label'],
                          'take': take})
            queue[0]['left'] -= take
            slot['left'] -= take
            turn = True
        if not turn:
            break
    copied = sum(step['take'] for step in steps)
    return {'steps': steps, 'copied': copied,
            'left_over': max(total_files - copied, 0),
            'targets': [slot['label'] for slot in slots]}


def looks_copied(files, total, share=0.20):
    """True when a target really holds a part of the catalog."""
    if not total:
        return False
    return int(files or 0) >= share * total


def render(rows, cap_bytes=CAP_BYTES, serving=None):
    """One short line per database; ``serving`` separates old from new."""
    lines = ['🗃 <b>Media databases</b>', '']
    for row in rows:
        label = f'#{row["label"]}'
        if row['error']:
            lines.append(f'{label} — ⚠️ {row["error"]}')
            continue
        tag = ''
        if serving is not None:
            tag = '' if row['label'] <= serving else ' · new'
        used = row['used'] or 0
        if cap_bytes and used / cap_bytes >= 0.9:
            tag += f' · ⚠️ {used / cap_bytes:.0%} full'
        lines.append(f'{label} · {int(row["files"] or 0):,} files · {size(used)} used'
                     f' · {size(row["free"])} free{tag}')
    lines.append('')
    lines.append(f'<i>Limit per database: {size(cap_bytes)} (free tier).</i>')
    return '\n'.join(lines)
