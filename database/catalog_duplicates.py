"""Bounded, ID-only cleanup of exact cross-shard catalog duplicates."""

import asyncio
from collections import defaultdict
from dataclasses import dataclass
import heapq

from pymongo import ASCENDING, ReadPreference

_BATCH = 512
_WRITE_BATCH = 100
MAX_COPIES = 2000


@dataclass(frozen=True)
class DuplicatePlan:
    # (file ID, shard to keep, other shards containing that exact ID)
    groups: tuple
    copies: int
    capped: bool


def primary_collections(collections):
    return tuple(col.with_options(read_preference=ReadPreference.PRIMARY) for col in collections)


async def collection_ids(collections):
    """Identify physical collections; two configured URIs might be aliases."""
    ids = []
    for col in collections:
        cursor = await col.database.list_collections(filter={'name': col.name})
        rows = await cursor.to_list(length=1)
        if not rows:  # Empty shard that has not been created yet.
            ids.append(None)
            continue
        identity = rows[0].get('info', {}).get('uuid')
        if identity is None or identity in ids:
            raise ValueError('Cannot verify that every media shard is a distinct collection')
        ids.append(identity)
    return tuple(ids)


async def _ids(cursor):
    while rows := await cursor.to_list(length=_BATCH):
        for row in rows:
            yield row['_id']
        await asyncio.sleep(0)


async def find_duplicates(collections, target_shard, *, max_copies=MAX_COPIES,
                          after=None, whole_groups=False, on_scan=None, on_match=None):
    """Merge the existing _id indexes without loading the catalog into RAM."""
    cursors = []
    groups = []
    copies = 0
    try:
        for col in collections:
            cursors.append(col.find(
                {'_id': {'$gt': after if after is not None else ''}}, {'_id': 1}, sort=[('_id', ASCENDING)],
                hint='_id_', collation={'locale': 'simple'}, batch_size=_BATCH,
            ))
        streams = [_ids(cursor) for cursor in cursors]
        heads = []
        for shard, stream in enumerate(streams):
            if (file_id := await anext(stream, None)) is not None:
                heapq.heappush(heads, (file_id, shard))
        while heads:
            file_id = heads[0][0]
            shards = []
            while heads and heads[0][0] == file_id:
                _, shard = heapq.heappop(heads)
                shards.append(shard)
                if (next_id := await anext(streams[shard], None)) is not None:
                    heapq.heappush(heads, (next_id, shard))
            if on_scan:
                await on_scan(len(shards))
            if len(shards) < 2:
                continue
            target = target_shard(file_id)
            keep = target if target in shards else shards[0]
            remove = tuple(shard for shard in shards if shard != keep)
            if not whole_groups:
                remove = remove[:max_copies - copies]
            groups.append((file_id, keep, remove))
            copies += len(remove)
            if on_match:
                on_match(len(remove))
            if copies >= max_copies:
                return DuplicatePlan(tuple(groups), copies, True)
        return DuplicatePlan(tuple(groups), copies, False)
    finally:
        await asyncio.gather(*(cursor.close() for cursor in cursors), return_exceptions=True)


async def delete_duplicates(collections, plan, expected_ids, *, on_delete, on_batch=None):
    """Recheck collection identities and every keeper before targeted deletes."""
    current_ids = await collection_ids(collections)
    if current_ids != expected_ids:
        raise ValueError('Media shard identities changed since preview; start a new scan')
    deleted = 0
    for offset in range(0, len(plan.groups), _WRITE_BATCH):
        block = plan.groups[offset:offset + _WRITE_BATCH]
        keepers = defaultdict(list)
        for file_id, keep, _ in block:
            keepers[keep].append(file_id)
        present = set()
        for keep, ids in keepers.items():
            cursor = collections[keep].find({'_id': {'$in': ids}}, {'_id': 1}, collation={'locale': 'simple'})
            present.update(row['_id'] for row in await cursor.to_list(length=len(ids)))
        removals = defaultdict(list)
        for file_id, _, shards in block:
            if file_id in present:
                for shard in shards:
                    removals[shard].append(file_id)
        for shard, ids in removals.items():
            try:
                result = await collections[shard].delete_many({'_id': {'$in': ids}}, collation={'locale': 'simple'})
                deleted += result.deleted_count
                if on_batch:
                    on_batch(result.deleted_count)
            finally:
                # Invalidate even if a write partially succeeds before an error.
                on_delete()
        await asyncio.sleep(0)
    return deleted
