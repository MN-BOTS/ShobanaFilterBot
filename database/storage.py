"""What is using MongoDB space, and what can be reclaimed safely.

Two levers matter on a nearly full cluster:

* the ``{file_name: 1}`` index — searches compile a regex with a word boundary,
  which a b-tree cannot serve, so the index is never read. Dropping it frees
  space and changes nothing about search results.
* stored ``caption`` values — only used by caption search and by ``{file_caption}``
  in a custom caption template. Removing them loses those two things, nothing else.
"""

import asyncio
import logging

from pymongo.errors import PyMongoError

LOGGER = logging.getLogger(__name__)

UNUSED_INDEX = 'file_name'
SYSTEM_DATABASES = ('admin', 'local', 'config')
CLUSTER_TIMEOUT = 8
_CAPTION_SAMPLE = 200


def is_storage_full(exc):
    """True for Atlas/MongoDB "writes are blocked, out of space" errors."""
    text = str(exc).lower()
    return (
        getattr(exc, 'code', None) == 8000
        or 'space quota' in text
        or 'writes are blocked' in text
        or 'over your space' in text
    )


def count(value):
    """Short count for admin reports: 12k, 2.54M."""
    if value is None:
        return '?'
    if value >= 1_000_000:
        return f'{value / 1_000_000:.2f}M'
    if value >= 1_000:
        return f'{value / 1_000:.0f}k'
    return str(value)


def size(value):
    """Bytes, for storage figures."""
    if value is None:
        return '?'
    for unit, factor in (('GB', 1_000_000_000), ('MB', 1_000_000), ('kB', 1_000)):
        if value >= factor:
            return f'{value / factor:.0f} {unit}' if unit != 'GB' else f'{value / factor:.2f} GB'
    return f'{value} B' 


def _label(position):
    return f'#{position}'


async def report(collections, *, sample=_CAPTION_SAMPLE, timeout=8):
    """Per-shard data/index sizes and an estimate of the caption share.

    A cluster that is over its quota can stop answering altogether, so the shards
    are read in parallel and every one gets a deadline: the report takes about as
    long as the slowest database, and one that never answers shows
    ``did not answer`` instead of hiding the others.
    """
    return list(await asyncio.gather(*[
        _shard_row(col, position, sample, timeout)
        for position, col in enumerate(collections, 1)]))


async def _shard_row(col, position, sample, timeout):
    row = {
        'label': _label(position), 'name': col.name, 'data': None,
        'indexes': {}, 'documents': None, 'caption_bytes': None,
        'caption_chars': None, 'text_index': '', 'error': '',
    }
    try:
        await asyncio.wait_for(_fill_row(row, col, sample), timeout)
    except asyncio.TimeoutError:
        row['error'] = f'did not answer in {timeout}s'
    except PyMongoError as exc:
        row['error'] = str(exc)
    return row


async def _fill_row(row, col, sample):
    stats = await col.database.command('collStats', col.name)
    row['data'] = stats.get('size')
    row['indexes'] = dict(stats.get('indexSizes') or {})
    row['documents'] = stats.get('count')
    try:
        for name, spec in (await col.index_information()).items():
            if _is_text_index(spec):
                row['text_index'] = name
                break
    except PyMongoError:
        pass
    if sample:
        row.update(await _caption_estimate(col, sample))


async def _caption_estimate(col, sample):
    """Average caption size from a small sample, scaled to the whole shard."""
    cursor = col.aggregate([
        {'$sample': {'size': sample}},
        {'$project': {'caption': 1}},
    ])
    docs = await cursor.to_list(length=sample)
    if not docs:
        return {}
    sizes = [len(str(doc.get('caption') or '').encode()) for doc in docs]
    total = await col.estimated_document_count()
    average = sum(sizes) / len(sizes)
    return {
        'caption_bytes': int(average * total),
        'caption_chars': int(average),
    }


def _is_text_index(spec):
    key = spec.get('key') if isinstance(spec, dict) else None
    if isinstance(key, (list, tuple)):
        return any(isinstance(item, (list, tuple)) and item and item[-1] == 'text'
                   for item in key)
    return False


async def drop_text_index(collections):
    """Drop the text index from every database; returns the bytes freed.

    Searches fall back to the regex path once a connected database has no text
    index, so this is for databases that are about to be removed.
    """
    freed, dropped, errors = 0, [], []
    for col in collections:
        try:
            info = await col.index_information()
        except PyMongoError as exc:
            errors.append(f'{col.name}: {str(exc)[:60]}')
            continue
        for name, spec in (info or {}).items():
            if name == '_id_' or not _is_text_index(spec):
                continue
            try:
                stats = await col.database.command('collStats', col.name)
                freed += int((stats.get('indexSizes') or {}).get(name, 0))
            except PyMongoError:
                pass
            try:
                await col.drop_index(name)
                dropped.append(f'{col.database.name}.{name}')
            except PyMongoError as exc:
                errors.append(f'{col.name}: {str(exc)[:60]}')
    return {'freed': freed, 'dropped': dropped, 'errors': errors}


async def scan_cluster(client, *, timeout=CLUSTER_TIMEOUT, collections_per_db=40,
                       cap_bytes=536870912):
    """Every database on a cluster (``/deletext``) and the text indexes in it.

    The client is a plain connection string, so this sees every database that
    string can reach — not only the ones the bot is configured with. A database
    that does not answer is listed with its error instead of being skipped.
    """
    try:
        names = await asyncio.wait_for(client.list_database_names(), timeout)
    except asyncio.TimeoutError:
        raise TimeoutError(f'the cluster did not answer in {timeout}s')
    rows = []
    for name in [name for name in names if name not in SYSTEM_DATABASES][:100]:
        rows.append(await _scan_database(client[name], name, timeout, collections_per_db,
                                         cap_bytes))
    return rows


async def _scan_database(database, name, timeout, limit, cap_bytes):
    row = {'name': name, 'text': [], 'freed': 0, 'collections': 0, 'error': '',
           'files': 0, 'used': 0, 'cap': cap_bytes}
    try:
        collections = await asyncio.wait_for(database.list_collection_names(), timeout)
        row['collections'] = len(collections)
        for cname in collections[:limit]:
            collection = database[cname]
            info = await asyncio.wait_for(collection.index_information(), timeout)
            indexes = [index for index, spec in (info or {}).items()
                       if _is_text_index(spec)]
            sizes = {}
            try:
                stats = await asyncio.wait_for(database.command('collStats', cname), timeout)
                sizes = stats.get('indexSizes') or {}
                row['used'] += int(stats.get('size') or 0) + sum(sizes.values())
                row['files'] += int(stats.get('count') or 0)
            except (asyncio.TimeoutError, PyMongoError):
                pass
            for index in indexes:
                size = int(sizes.get(index, 0))
                row['text'].append({'collection': cname, 'index': index, 'bytes': size})
                row['freed'] += size
    except asyncio.TimeoutError:
        row['error'] = f'did not answer in {timeout}s'
    except PyMongoError as exc:
        row['error'] = str(exc)[:80]
    return row


async def drop_text_indexes_in(client, rows, progress=None):
    """Drop every text index found by :func:`scan_cluster`; returns the total."""
    freed, dropped, errors = 0, [], []
    for row in rows:
        if row.get('error'):
            continue
        database = client[row['name']]
        for item in row.get('text') or []:
            try:
                await database[item['collection']].drop_index(item['index'])
            except PyMongoError as exc:
                errors.append(f'{row["name"]}.{item["index"]}: {str(exc)[:60]}')
                continue
            freed += int(item.get('bytes') or 0)
            dropped.append(f'{row["name"]}.{item["index"]}')
            if progress:
                progress(row, item, freed)
    return {'freed': freed, 'dropped': dropped, 'errors': errors}


async def drop_unused_indexes(collections, *, text=True):
    """Drop the indexes nothing reads; returns the bytes freed.

    ``text`` also drops the text index — on a free cluster it costs 150-250 MB
    per database, and searches fall back to the regex path without it.
    """
    freed, dropped, errors = 0, [], []
    kinds = [drop_unused_index(collections)]
    if text:
        kinds.append(drop_text_index(collections))
    for result in await _gather(kinds):
        freed += int(result.get('freed') or 0)
        dropped += list(result.get('dropped') or [])
        errors += list(result.get('errors') or [])
    return {'freed': freed, 'dropped': dropped, 'errors': errors}


async def _gather(awaitables):
    import asyncio

    return await asyncio.gather(*awaitables)


async def drop_unused_index(collections):
    """Drop the ``{file_name: 1}`` index everywhere; return the bytes freed."""
    freed = 0
    dropped = []
    errors = []
    for col in collections:
        try:
            stats = await col.database.command('collStats', col.name)
        except PyMongoError:
            stats = {}
        sizes = stats.get('indexSizes') or {}
        try:
            names = set((await col.index_information()).keys())
        except PyMongoError:
            names = set(sizes)
        if UNUSED_INDEX not in names:
            continue
        freed += int(sizes.get(UNUSED_INDEX, 0))
        try:
            await col.drop_index(UNUSED_INDEX)
            dropped.append(col.name)
        except PyMongoError as exc:
            errors.append(f'{col.name}: {exc}')
    return {'freed': freed, 'dropped': dropped, 'errors': errors}


async def strip_captions(collections, *, batch=500, pause=0.2):
    """Remove stored captions in batches; returns documents touched."""
    touched = 0
    errors = []
    for col in collections:
        last_id = None
        while True:
            query = {'caption': {'$nin': [None, '']}}
            if last_id is not None:
                query['_id'] = {'$gt': last_id}
            docs = (
                await col.find(query, {'_id': 1})
                .sort('_id', 1)
                .limit(batch)
                .to_list(length=batch)
            )
            if not docs:
                break
            ids = [doc['_id'] for doc in docs]
            if ids[-1] == last_id:
                break
            try:
                await col.update_many({'_id': {'$in': ids}}, {'$unset': {'caption': ''}})
            except PyMongoError as exc:
                errors.append(f'{col.name}: {exc}')
                break
            last_id = ids[-1]
            touched += len(ids)
            LOGGER.info("Caption cleanup: %s %d documents", col.name, touched)
            await _sleep(pause)
    return {'documents': touched, 'errors': errors}


async def _sleep(seconds):
    import asyncio

    if seconds:
        await asyncio.sleep(seconds)


def looks_like_caption_search(value):
    """True if a custom caption template would show the stored caption."""
    return bool(value) and '{file_caption}' in str(value)


def caption_search_enabled(use_caption_filter, custom_caption=None):
    """Captions matter if they are searched or shown by the template."""
    return bool(use_caption_filter) or looks_like_caption_search(custom_caption)
