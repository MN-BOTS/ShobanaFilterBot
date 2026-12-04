"""Low-memory MongoDB catalog iteration using indexed keyset pages."""
import heapq
from collections import deque


async def iter_unique_catalog(collections, *, batch_size=32, after=None):
    """Yield each string file ID once across shards, in simple _id order.

    Reopen bounded cursors using keyset pagination; no catalog-sized list and
    no long-lived server cursor while Telegram is rate-limited.
    """
    buffers = [deque() for _ in collections]
    after = [after or ''] * len(collections)
    finished = [False] * len(collections)

    async def next_record(index):
        if not buffers[index] and not finished[index]:
            cursor = collections[index].find(
                {'_id': {'$gt': after[index]}}, {'_id': 1, 'file_name': 1},
                sort=[('_id', 1)], hint='_id_', collation={'locale': 'simple'}, batch_size=batch_size,
            ).limit(batch_size)
            try:
                records = await cursor.to_list(length=batch_size)
            finally:
                await cursor.close()
            buffers[index].extend(records)
            if len(records) < batch_size:
                finished[index] = True
        if buffers[index]:
            row = buffers[index].popleft()
            after[index] = row['_id']
            return row
        return None

    heap = []
    for shard in range(len(collections)):
        row = await next_record(shard)
        if row is not None:
            heapq.heappush(heap, (row['_id'], shard, row))
    last_id = None
    while heap:
        file_id, shard, row = heapq.heappop(heap)
        next_row = await next_record(shard)
        if next_row is not None:
            heapq.heappush(heap, (next_row['_id'], shard, next_row))
        if file_id != last_id:
            last_id = file_id
            yield row
