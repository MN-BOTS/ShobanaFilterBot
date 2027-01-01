"""Keep MongoDB connections hot so a quiet bot answers its first search fast.

A bot that has been idle for a few minutes loses its sockets and the DNS
answer; the next search then pays a TCP + TLS handshake on top of the query.
One tiny ``ping`` per database every couple of minutes prevents that.
"""

import asyncio


async def keep_warm(get_collections, interval=120):
    """Ping every database returned by ``get_collections`` forever."""
    while True:
        for col in get_collections() or ():
            try:
                await col.database.command('ping')
            except Exception:  # a sleeping database must not stop the loop
                pass
        await asyncio.sleep(interval)
