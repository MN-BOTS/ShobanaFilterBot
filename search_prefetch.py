"""Keep the titles people actually search hot in the page cache.

A cached page lives `SEARCH_CACHE_TTL` seconds (5 minutes). For the handful of
titles a group searches all evening, that expiry is the difference between a
5 ms reply and a 700 ms one. This counts the searches the bot answers and
re-runs the most popular ones in the background, so their pages never lapse.
"""

import asyncio
import logging
from collections import Counter

LOGGER = logging.getLogger(__name__)

TRACKED = 2000      # distinct queries remembered
TOP = 20            # pages kept warm
MIN_LENGTH = 3


COUNT = Counter()


def remember(query):
    """Count one answered search (never raises)."""
    text = (query or '').strip().lower()
    if len(text) < MIN_LENGTH:
        return
    COUNT[text] += 1
    if len(COUNT) > TRACKED:
        for stale, _ in COUNT.most_common()[TRACKED // 4:]:
            COUNT.pop(stale, None)


def popular(limit=TOP):
    """The most searched queries, most popular first."""
    return [query for query, _ in COUNT.most_common(limit)]


async def refresh(fetch, interval=240, limit=TOP, pause=0.3):
    """Re-run the popular searches forever, keeping their pages cached.

    ``fetch`` is the bot's own search entry point; its pages land in the cache
    the real searches read, so the work is never wasted.
    """
    while True:
        try:
            queries = popular(limit)
        except Exception:
            queries = []
        for query in queries:
            try:
                await fetch(query)
            except Exception:
                LOGGER.debug('Prefetch failed for %r', query, exc_info=True)
            await asyncio.sleep(pause)
        await asyncio.sleep(interval)
