"""Opt-in MongoDB text-index search for the media collections.

The default catalog search matches ``file_name`` with an unanchored,
case-insensitive regex. MongoDB cannot use any index for that, so every miss
scans (and in-memory sorts) the whole collection — seconds on a large catalog.

A ``text`` index is maintained by MongoDB itself, so this path needs no
backfill script and no extra field on existing documents.

Several words
-------------
MongoDB's ``$text`` operator ORs its terms, so the whole query must never be
sent: ``salt n pepper 2011`` would match every document containing ``2011``
and return unrelated titles. Instead the **most distinctive word** is sent
(longest word that is not a codec/language/year tag), and the caller's own
``file_name`` regex filters those candidates. The index supplies the
candidates, the regex decides the answer, so the documents returned are the
ones the regex search would return — only found without scanning.

A word the text index does not carry (a stopword, ``n``, punctuation) yields
no candidates; an empty page is then handed back to the regex search, which
also covers partial words. Results never change, only the time to find them.

Everything else — no match, index missing or still building, timeout, any
MongoDB error — returns ``None`` and the caller runs the original regex
search unchanged.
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
# A query that answers proves the index is there: stop re-checking it every
# minute (each check is a round trip per shard, on the search path).
_TRUSTED_TTL = 900
_RETRY_DELAY = 30
_MAX_OFFSET = 2500
_MAX_LIMIT = 100

_WORD_SPLIT = re.compile(r"[^0-9A-Za-z]+")

# Words that appear in a large share of filenames: a poor candidate to narrow
# on, because the index would hand back most of the catalog.
_COMMON = frozenset("""
    mkv mp4 avi m4v web dl hdrip webrip webdl hdtv brrip bluray dvdrip hdcam
    predvd camrip x264 x265 h264 hevc avc aac ac3 720p 1080p 2160p 480p 360p
    hq esub esubs sub subs multi audio dual dubbed movie movies full new the
    and of in a an hindi malayalam tamil telugu kannada english eng mal tam
    moviezone kerala
""".split())

DEFAULT_INDEX_NAME = 'file_name_text'


def text_query(query):
    """Flatten a user query into a ``$text`` search string, or ``''``.

    ``$text`` has its own mini-language: ``-term`` negates, ``"a b"`` is a
    phrase, ``\\`` escapes. Splitting on everything that is not alphanumeric
    keeps user input literal, so a stray ``-`` or quote can never change the
    meaning of a search or make MongoDB raise.
    """
    words = [word for word in _WORD_SPLIT.split(query or '') if word]
    return ' '.join(words)[:200]


def distinctive_term(query):
    """The word most likely to narrow the search: long, and not a common tag."""
    words = [word for word in _WORD_SPLIT.split(query or '') if word]
    if not words:
        return ''
    # A bare year ("2018") appears in a huge share of filenames, so words beat
    # numbers; among words, longer and non-tag words beat shorter ones.
    ranked = sorted(words, key=lambda word: (
        word.lower() in _COMMON, word.isdigit(), -len(word),
    ))
    return ranked[0][:64]


class TextCatalogSearch:
    def __init__(self, collections, index_name=DEFAULT_INDEX_NAME):
        self._collections = tuple(collections)
        self._index = index_name or DEFAULT_INDEX_NAME
        self._ready_until = 0
        self._retry_at = 0
        self._status_lock = asyncio.Lock()
        self._logged = set()

    async def search(self, query, file_type, offset, limit, fast, name_filter=None):
        """Return a page tuple ``(docs, next_offset, total)``, or ``None``.

        ``name_filter`` is the caller's regex filter (``{'file_name': regex}``).
        It is mandatory: without it the ``$text`` OR could return unrelated
        titles, so refusing to answer is the safer choice.
        """
        text = text_query(query)
        if not text:
            return None
        if ' ' in text:
            # Several words: send only the most distinctive one; the caller's
            # regex still decides which candidates are real matches.
            text = distinctive_term(text)
        if (not text
                or not name_filter
                or not (0 <= offset <= _MAX_OFFSET and 1 <= limit <= _MAX_LIMIT)
                or time.monotonic() < self._retry_at):
            return None
        try:
            page = await asyncio.wait_for(
                self._query(text, file_type, offset, limit, fast, name_filter), _TIMEOUT
            )
        except (PyMongoError, asyncio.TimeoutError, ValueError, TypeError):
            self._ready_until = 0
            if time.monotonic() >= self._retry_at:
                self._retry_at = time.monotonic() + _RETRY_DELAY
                LOGGER.warning('Text-index search unavailable; using regex search')
            return None
        if page is not None:
            # The index just answered; no need to re-verify it for a while.
            self._ready_until = max(self._ready_until, time.monotonic() + _TRUSTED_TTL)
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
                notice = ('Text-index search needs a text index named %r on every '
                          'media shard; using regex search' % self._index)
                if notice not in self._logged:
                    self._logged.add(notice)
                    LOGGER.info("%s", notice)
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

    async def _query(self, text, file_type, offset, limit, fast, name_filter):
        if not await self._ensure_indexes():
            return None
        # $text narrows the candidates through the index; the regex keeps the
        # answer identical to the regex search.
        search_filter = dict(name_filter)
        search_filter['$text'] = {'$search': text}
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
