"""Opt-in MongoDB text-index search for the media collections.

The default catalog search matches ``file_name`` with an unanchored,
case-insensitive regex. MongoDB cannot use any index for that, so every miss
scans (and in-memory sorts) the whole collection — seconds on a large catalog.

A ``text`` index is maintained by MongoDB itself, so this path needs no
backfill script and no extra field on existing documents: enable
``MONGO_TEXT_SEARCH`` and the index is created on the next startup.

It is deliberately *additive*. :meth:`TextCatalogSearch.search` returns
``None`` whenever it cannot answer (index missing, timeout, error, or no
match at all), and the caller then runs the original regex search. Behaviour
is therefore identical to before; only the common "that title exists" case
gets the fast path.
"""

import asyncio
import logging
import re
import time

from pymongo.errors import PyMongoError

from database.atlas_search import MEDIA_PROJECTION

LOGGER = logging.getLogger(__name__)
_MAX_TIME_MS = 2000
_TIMEOUT = 3
_STATUS_TTL = 60
_RETRY_DELAY = 30
_MAX_OFFSET = 2500
_MAX_LIMIT = 100

_WORD_SPLIT = re.compile(r"[^0-9A-Za-z]+")

DEFAULT_INDEX_NAME = 'file_name_text'


def text_query(query):
    """Flatten a user query into a ``$text`` search string, or ``''``.

    ``$text`` has its own mini-language: ``-term`` negates, ``"a b"`` is a
    phrase, ``\"`` escapes. Splitting on everything that is not alphanumeric
    keeps user input literal, so a stray ``-`` or quote can never change the
    meaning of a search or make MongoDB raise.
    """
    words = [word for word in _WORD_SPLIT.split(query or '') if word]
    return ' '.join(words)[:200]


class TextCatalogSearch:
    def __init__(self, collections, index_name=DEFAULT_INDEX_NAME):
        self._collections = tuple(collections)
        self._index = index_name or DEFAULT_INDEX_NAME
        self._ready_until = 0
        self._retry_at = 0
        self._status_lock = asyncio.Lock()

    async def search(self, query, file_type, offset, limit, fast):
        """Return a page tuple ``(docs, next_offset, total)``, or ``None``."""
        text = text_query(query)
        if (not text
                or not (0 <= offset <= _MAX_OFFSET and 1 <= limit <= _MAX_LIMIT)
                or time.monotonic() < self._retry_at):
            return None
        try:
            page = await asyncio.wait_for(
                self._query(text, file_type, offset, limit, fast), _TIMEOUT
            )
        except (PyMongoError, asyncio.TimeoutError, ValueError, TypeError):
            self._ready_until = 0
            if time.monotonic() >= self._retry_at:
                self._retry_at = time.monotonic() + _RETRY_DELAY
                LOGGER.warning('Text-index search unavailable; using regex search')
            return None
        if page is not None and not page[0]:
            # No match: let the regex search decide, it also finds partial words.
            return None
        return page

    async def _ensure_indexes(self):
        if time.monotonic() < self._ready_until:
            return True
        async with self._status_lock:
            now = time.monotonic()
            if now < self._ready_until:
                return True
            if now < self._retry_at:
                return False
            ready = True
            for col in self._collections:
                info = await col.index_information()
                if not any(self._index in name or self._has_text_key(spec)
                           for name, spec in info.items()):
                    ready = False
                    break
            if not ready:
                self._retry_at = time.monotonic() + _RETRY_DELAY
                LOGGER.warning(
                    'Text-index search needs a text index named %r on every media '
                    'shard; using regex search', self._index,
                )
                return False
            self._ready_until = time.monotonic() + _STATUS_TTL
            LOGGER.info('Text-index search verified on %d MongoDB media shard(s)',
                        len(self._collections))
            return True

    @staticmethod
    def _has_text_key(spec):
        key = spec.get('key') if isinstance(spec, dict) else None
        if isinstance(key, dict):
            return 'text' in key.values()
        if isinstance(key, (list, tuple)):
            return any(isinstance(item, (list, tuple)) and item and item[-1] == 'text'
                       for item in key)
        return False

    async def _query(self, text, file_type, offset, limit, fast):
        if not await self._ensure_indexes():
            return None
        search_filter = {'$text': {'$search': text}}
        if file_type:
            search_filter['file_type'] = file_type
        single = len(self._collections) == 1
        page_size = limit + int(bool(fast))
        per_shard_limit = page_size if single else offset + page_size

        async def read_shard(col):
            cursor = col.find(search_filter, MEDIA_PROJECTION, max_time_ms=_MAX_TIME_MS)
            cursor = cursor.sort('created_at', -1)
            if single and offset:
                cursor = cursor.skip(offset)
            cursor = cursor.limit(per_shard_limit)
            return await cursor.to_list(length=per_shard_limit)

        queries = [read_shard(col) for col in self._collections]
        if not fast:
            queries.extend(col.count_documents(search_filter) for col in self._collections)
        answers = await _all(queries)
        parts = answers[:len(self._collections)]
        if single:
            page = parts[0]
        else:
            rows = sorted((doc for part in parts for doc in part),
                          key=lambda doc: doc.get('created_at', 0), reverse=True)
            page = rows[offset:offset + page_size]
        if fast:
            has_more = len(page) > limit
            page = page[:limit]
            total = offset + len(page) + int(has_more)
        else:
            total = sum(answers[len(self._collections):])
            has_more = offset + limit < total
        return page, offset + limit if has_more else '', total


async def _all(coroutines):
    # Never leave shard reads running once another shard has failed.
    results = await asyncio.gather(*coroutines, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results
