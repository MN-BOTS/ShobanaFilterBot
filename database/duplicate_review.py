"""Read-only, bounded review of same-name/same-size records in MongoDB."""
import asyncio
import heapq

_INDEX = [('file_name', 1), ('file_size', 1), ('_id', 1)]
_BATCH = 128


async def review_candidates(collections, *, max_records=100_000, max_groups=20, on_scan=None,
                            after=None, carry=None):
    """Merge indexed shard streams. A match is only a candidate, not proof.

    Requires a simple-collation compound index; never launches a blocking sort
    or creates an expensive index while the bot is serving traffic.
    """
    cursors = []
    rows = []
    try:
        for col in collections:
            indexes = await col.index_information()
            name = next((name for name, spec in indexes.items()
                         if list(spec.get('key', []))[:3] == _INDEX
                         and not spec.get('partialFilterExpression')
                         and not spec.get('sparse')
                         and (not spec.get('collation') or spec['collation'].get('locale') == 'simple')), None)
            if name is None:
                raise ValueError('Review needs a simple-collation index on file_name, file_size, _id on every media collection. See README.')
            query = {'file_name': {'$type': 'string'}, 'file_size': {'$type': ['int', 'long']}, '_id': {'$type': 'string'}}
            if after is not None:
                name_after, size_after, id_after = after
                query['$or'] = [
                    {'file_name': {'$gt': name_after}},
                    {'file_name': name_after, 'file_size': {'$gt': size_after}},
                    {'file_name': name_after, 'file_size': size_after, '_id': {'$gt': id_after}},
                ]
            cursor = col.find(
                query,
                {'file_name': 1, 'file_size': 1, '_id': 1},
                sort=_INDEX, hint=name, collation={'locale': 'simple'}, batch_size=_BATCH,
            )
            cursors.append(cursor)

        async def records(cursor):
            while batch := await cursor.to_list(length=_BATCH):
                for record in batch:
                    yield (record['file_name'], record['file_size'], record['_id'])
                await asyncio.sleep(0.05)

        streams = [records(cursor) for cursor in cursors]
        heap = []
        for shard, stream in enumerate(streams):
            item = await anext(stream, None)
            if item is not None:
                heapq.heappush(heap, (item, shard))
        scanned = 0
        key, prior_ids = carry if carry else (None, ())
        ids = set(prior_ids)
        last_item = after
        while heap and scanned < max_records and len(rows) < max_groups:
            item, shard = heapq.heappop(heap)
            last_item = item
            current = item[:2]
            if key is not None and current != key:
                if len(ids) > 1:
                    rows.append((key[0], key[1], tuple(sorted(ids))[:3], len(ids)))
                ids.clear()
            key = current
            # Only retain enough distinct IDs to prove a candidate; exact
            # totals may be lower bounds in enormous identical-name groups.
            if len(ids) < 4:
                ids.add(item[2])
            scanned += 1
            if on_scan:
                await on_scan(1)
            next_item = await anext(streams[shard], None)
            if next_item is not None:
                heapq.heappush(heap, (next_item, shard))
        if not heap and key is not None and len(ids) > 1 and len(rows) < max_groups:
            rows.append((key[0], key[1], tuple(sorted(ids))[:3], len(ids)))
        checkpoint = (last_item, (key, tuple(ids))) if heap else None
        return rows, scanned, checkpoint
    finally:
        await asyncio.gather(*(cursor.close() for cursor in cursors), return_exceptions=True)
