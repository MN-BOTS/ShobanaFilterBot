"""Copy the bot's own database — users, chats, settings, filters — to another cluster.

The catalog copy only moves the files. Who the users are, which groups are
connected, the admin panel's settings and the `/mongo` checkpoint all live in the
database named by ``DATABASE_NAME`` on ``DATABASE_URI``; before that URI is
replaced, those collections have to exist on the new cluster too.
"""

import inspect
import logging

from pymongo.errors import BulkWriteError, OperationFailure

LOGGER = logging.getLogger(__name__)

BATCH = 1000
SYSTEM_PREFIX = 'system.'
INDEX_OPTIONS = {'unique': True, 'sparse': True, 'expireAfterSeconds': True,
                 'partialFilterExpression': True, 'collation': True}


async def _cursor(value):
    """Motor hands back a coroutine; a plain async cursor is already iterable."""
    if inspect.isawaitable(value):
        value = await value
    return value


def _name(info):
    return info.get('name') if isinstance(info, dict) else getattr(info, 'name', None)


async def collection_names(database, skip=()):
    """Every real collection, without the media catalog and MongoDB's own."""
    names = []
    cursor = await _cursor(database.list_collections())
    async for info in cursor:
        name = _name(info)
        if not name or name.startswith(SYSTEM_PREFIX) or name in skip:
            continue
        if isinstance(info, dict) and info.get('type') == 'view':
            continue
        names.append(name)
    return sorted(names)


async def copy_indexes(source, target):
    """Recreate the source's indexes, so unique rules and TTLs still apply."""
    created = 0
    cursor = await _cursor(source.list_indexes())
    async for info in cursor:
        name = _name(info) if 'name' in info else None
        if name in (None, '_id_'):
            continue
        key = list((info.get('key') or {}).items())
        if not key:
            continue
        options = {option: info[option] for option in INDEX_OPTIONS if option in info}
        try:
            await target.create_index(key, name=name, **options)
            created += 1
        except OperationFailure as exc:
            LOGGER.warning('Index %s not recreated on %s: %s', name, target.name, exc)
    return created


async def copy_collection(source, target, batch=BATCH, stop=None, progress=None):
    """Copy every document of one collection; already-present ones are skipped."""
    await copy_indexes(source, target)
    copied = duplicates = 0
    last_id = None
    while True:
        if stop is not None and stop.is_set():
            break
        query = {} if last_id is None else {'_id': {'$gt': last_id}}
        docs = await source.find(query).sort('_id', 1).limit(batch).to_list(length=batch)
        if not docs:
            break
        last_id = docs[-1]['_id']
        already = 0
        try:
            await target.insert_many(docs, ordered=False)
        except BulkWriteError as exc:
            errors = (exc.details or {}).get('writeErrors') or []
            if any(error.get('code') != 11000 for error in errors):
                raise
            already = len(errors)
        duplicates += already
        copied += len(docs) - already
        if progress:
            progress(copied, duplicates)
    return {'copied': copied, 'duplicates': duplicates}


async def copy_database(source_db, target_db, skip=(), batch=BATCH, stop=None, progress=None):
    """Copy each collection of the bot's database into ``target_db``."""
    result = {}
    for name in await collection_names(source_db, skip=skip):
        if stop is not None and stop.is_set():
            break
        copied, duplicates = 0, 0

        def report(moved, dupes, _name=name):
            nonlocal copied, duplicates
            copied, duplicates = moved, dupes
            if progress:
                progress(_name, moved, dupes)

        try:
            counts = await copy_collection(source_db[name], target_db[name],
                                           batch=batch, stop=stop, progress=report)
        except Exception:
            LOGGER.exception('Could not copy the %s collection', name)
            result[name] = {'copied': copied, 'duplicates': duplicates, 'error': True}
            continue
        result[name] = {'copied': counts['copied'], 'duplicates': counts['duplicates']}
    return result
