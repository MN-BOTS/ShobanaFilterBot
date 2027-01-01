#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot
import logging
import os
from struct import pack
import re
import unicodedata
import base64
import asyncio
import time
from pyrogram.file_id import FileId
from pymongo.errors import DuplicateKeyError, OperationFailure
from database.mongo_clients import mongo_client
import hashlib
import itertools
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from database.atlas_search import AtlasCatalogSearch, MEDIA_PROJECTION
from database.search_cache import SearchCache
from database.storage import is_storage_full
from database.text_search import (
    DEFAULT_INDEX_NAME as DEFAULT_TEXT_INDEX, TextCatalogSearch,
)
from sqlalchemy import text

from info import (
    DATABASE_URI, DATABASE_NAME, COLLECTION_NAME, USE_CAPTION_FILTER, SEARCH_CACHE_TTL,
    MONGO_FILE_NAME_INDEX,
    EMPTY_SEARCH_TTL,
    DATABASE_URI2, DATABASE_URI3, DATABASE_URI4, DATABASE_URI5,
    DATABASE_NAME2, DATABASE_NAME3, DATABASE_NAME4, DATABASE_NAME5,
    MONGO_INDEXED_SEARCH, MONGO_SEARCH_INDEX,
    MONGO_TEXT_SEARCH, MONGO_TEXT_INDEX,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

try:
    from info import SEARCH_CACHE_CAPACITY
except ImportError:  # a settings module that predates the option
    SEARCH_CACHE_CAPACITY = 512
try:
    _CACHE_CAPACITY = max(32, int(SEARCH_CACHE_CAPACITY))
except (TypeError, ValueError):
    _CACHE_CAPACITY = 512

_SEARCH_CACHE = SearchCache(
    ttl=SEARCH_CACHE_TTL,
    empty_ttl=EMPTY_SEARCH_TTL,
    capacity=_CACHE_CAPACITY,
    is_empty=lambda page: not page[0],
)
# Cache the first few pages of a search as one prefix window and slice later
# NEXT/BACK requests from it instead of re-running the database search (and,
# for exact searches, the COUNT) for every page. Ten pages is enough for the
# normal paging flow while staying inside the search cache TTL.
_SEARCH_PREFIX_PAGES = 10
_SEARCH_PREFIX_MAX_RESULTS = 500
_CATALOG_DELETE_LOCK = asyncio.Lock()


def _finish_search(files, next_offset, total_results, started_at, return_time):
    elapsed = round(time.perf_counter() - started_at, 3)
    if return_time:
        return files, next_offset, total_results, elapsed
    return files, next_offset, total_results


def _mark(stats, key, started_at):
    """Record a millisecond span in the caller's profiling dict, if any.

    ``stats`` is None for normal users, so this stays a no-op on the hot path.
    """
    if stats is not None:
        stats[key] = round((time.perf_counter() - started_at) * 1000, 1)

USE_MONGO = bool(DATABASE_URI)
_rust_search = None
_atlas_search = None
_text_search = None
_BACKGROUND_TASKS = set()


async def close_search_worker():
    await _SEARCH_CACHE.cancel_pending()
    if _rust_search is not None:
        await _rust_search.close()


if not USE_MONGO:
    from database.sql_store import store

    # Searches/retrieval use synchronous SQLAlchemy in threads. Keep read
    # concurrency bounded, leaving pool capacity for indexing and other writes.
    _sql_read_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="catalog-sql")

    async def _run_sql_read(fn, *args):
        return await asyncio.get_running_loop().run_in_executor(_sql_read_pool, fn, *args)


class SQLMediaDoc(dict):
    def __getattr__(self, item):
        if item == 'file_id':
            return self.get('file_id') or self.get('_id')
        if item == '_id':
            return self.get('_id') or self.get('file_id')
        return self.get(item)


class SQLDeleteResult:
    def __init__(self, deleted_count=0):
        self.deleted_count = deleted_count


class SQLCursor:
    def __init__(self, docs, projection=None):
        self.docs = docs
        self._skip = 0
        self._limit = None
        self.projection = projection

    def sort(self, field, direction):
        reverse = direction == -1
        key = 'created_at' if field == '$natural' else field
        self.docs.sort(key=lambda d: d.get(key), reverse=reverse)
        return self

    def skip(self, value):
        self._skip = value
        return self

    def limit(self, value):
        self._limit = value
        return self

    async def to_list(self, length=None):
        docs = self.docs[self._skip:]
        if self._limit is not None:
            docs = docs[: self._limit]
        if length is not None:
            docs = docs[:length]
        if self.projection is not None:
            keys = [k for k, v in self.projection.items() if v]
            projected = []
            for d in docs:
                item = SQLMediaDoc()
                for k in keys:
                    if k == '_id':
                        item['_id'] = d.get('file_id')
                    elif k in d:
                        item[k] = d[k]
                projected.append(item)
            return projected
        return [_as_media_doc(d) for d in docs]


def _as_media_doc(doc):
    if doc is None:
        return SQLMediaDoc()
    d = SQLMediaDoc(doc)
    if d.get('file_id') is None and d.get('_id') is not None:
        d['file_id'] = d.get('_id')
    if d.get('_id') is None and d.get('file_id') is not None:
        d['_id'] = d.get('file_id')
    return d


def _match_filter(doc, query):
    if not query:
        return True
    for key, val in query.items():
        if key == '$or':
            if not any(_match_filter(doc, cond) for cond in val):
                return False
            continue
        if key == '_id':
            if isinstance(val, dict) and '$in' in val:
                if (doc.get('file_id') or doc.get('_id')) not in val['$in']:
                    return False
            elif (doc.get('file_id') or doc.get('_id')) != val:
                return False
            continue

        target = doc.get(key)
        if isinstance(val, re.Pattern):
            if not val.search(str(target or '')):
                return False
        else:
            if target != val:
                return False
    return True


class SQLMediaCollection:
    async def _all_docs(self):
        with store.begin() as conn:
            rows = conn.execute(text("SELECT file_id, file_name, file_size, file_type, mime_type, caption, created_at FROM media")).fetchall()
        return [_sql_row_to_doc(row) for row in rows]

    async def find(self, query=None, projection=None):
        docs = [d for d in await self._all_docs() if _match_filter(d, query or {})]
        return SQLCursor(docs, projection=projection)

    async def delete_many(self, query):
        docs = [d for d in await self._all_docs() if _match_filter(d, query)]
        ids = [d['file_id'] for d in docs]
        if not ids:
            return SQLDeleteResult(0)
        with store.begin() as conn:
            for fid in ids:
                conn.execute(text("DELETE FROM media WHERE file_id=:fid"), {"fid": fid})
        _SEARCH_CACHE.invalidate()
        return SQLDeleteResult(len(ids))

    async def delete_one(self, query):
        docs = [d for d in await self._all_docs() if _match_filter(d, query)]
        if not docs:
            return SQLDeleteResult(0)
        fid = docs[0]['file_id']
        with store.begin() as conn:
            conn.execute(text("DELETE FROM media WHERE file_id=:fid"), {"fid": fid})
        _SEARCH_CACHE.invalidate()
        return SQLDeleteResult(1)

    async def drop(self):
        with store.begin() as conn:
            conn.execute(text("DELETE FROM media"))
        _SEARCH_CACHE.invalidate()


if USE_MONGO:
    from database.rust_search import RustSearchWorker

    _mongo_defs = [
        (DATABASE_URI, DATABASE_NAME),
        (DATABASE_URI2, DATABASE_NAME2),
        (DATABASE_URI3, DATABASE_NAME3),
        (DATABASE_URI4, DATABASE_NAME4),
        (DATABASE_URI5, DATABASE_NAME5),
    ]
    _seen = set()
    _mongo_collections = []
    _shards = []
    _staging = []  # copy targets added from chat: uri, db_name, collection, flags
    for uri, db_name in _mongo_defs:
        if not uri:
            continue
        key = (uri.strip(), (db_name or DATABASE_NAME).strip())
        if key in _seen:
            continue
        _seen.add(key)
        _shards.append(key)
        client = mongo_client(key[0])
        _mongo_collections.append(client[key[1]][COLLECTION_NAME])

    if not _mongo_collections:
        raise RuntimeError("At least one MongoDB URI is required when DATABASE_URI mode is enabled")

    _write_rotation = itertools.count()
    _shard_full_until = {}

    _rust_search = RustSearchWorker(os.environ.get("RUST_SEARCH_WORKER"), _shards, COLLECTION_NAME)
    if MONGO_INDEXED_SEARCH and not USE_CAPTION_FILTER:
        _atlas_search = AtlasCatalogSearch(_mongo_collections, MONGO_SEARCH_INDEX)
    elif MONGO_INDEXED_SEARCH:
        logger.info("Indexed title search disabled because caption search is enabled")
    if MONGO_TEXT_SEARCH:
        if USE_CAPTION_FILTER:
            logger.info("Text-index search disabled because caption search is enabled")
        else:
            _text_search = TextCatalogSearch(_mongo_collections, MONGO_TEXT_INDEX)
    MONGO_SHARD_COUNT = len(_mongo_collections)
    logger.info("Media DB shards enabled: %d", MONGO_SHARD_COUNT)

    class MongoUnionCursor:
        def __init__(self, query=None, projection=None):
            self.query = query or {}
            self.projection = projection
            self._sort = None
            self._skip = 0
            self._limit = None

        def sort(self, field, direction):
            self._sort = (field, direction)
            return self

        def skip(self, value):
            self._skip = value
            return self

        def limit(self, value):
            self._limit = value
            return self

        async def to_list(self, length=None):
            requested = self._limit if self._limit is not None else length
            per_shard_limit = self._skip + requested if requested is not None else None

            if MONGO_SHARD_COUNT == 1:
                cursor = _mongo_collections[0].find(self.query, self.projection)
                if self._sort:
                    field, direction = self._sort
                    sort_field = 'created_at' if field == '$natural' else field
                    cursor = cursor.sort(sort_field, direction)
                if self._skip:
                    cursor = cursor.skip(self._skip)
                if requested is not None:
                    cursor = cursor.limit(requested)
                docs = await cursor.to_list(length=requested)
                return [_as_media_doc(d) for d in docs]

            async def _fetch(col):
                cursor = col.find(self.query, self.projection)
                if self._sort:
                    field, direction = self._sort
                    sort_field = 'created_at' if field == '$natural' else field
                    cursor = cursor.sort(sort_field, direction)
                if per_shard_limit is not None:
                    cursor = cursor.limit(per_shard_limit)
                docs = await cursor.to_list(length=per_shard_limit)
                return [_as_media_doc(d) for d in docs]

            parts = await asyncio.gather(*[_fetch(c) for c in _mongo_collections])
            docs = [d for part in parts for d in part]

            if self._sort:
                field, direction = self._sort
                reverse = direction == -1
                key = 'created_at' if field in ('$natural', '_id') else field
                docs.sort(key=lambda d: d.get(key, 0), reverse=reverse)

            docs = docs[self._skip:]
            cap = requested
            if cap is not None:
                docs = docs[:cap]
            if length is not None:
                docs = docs[:length]
            return docs

    class MongoMergedCollection:
        async def find(self, query=None, projection=None):
            return MongoUnionCursor(query=query, projection=projection)

        async def delete_many(self, query):
            async with _CATALOG_DELETE_LOCK:
                results = await asyncio.gather(*[col.delete_many(query) for col in _mongo_collections])
                deleted_count = sum(r.deleted_count for r in results)
                if deleted_count:
                    _SEARCH_CACHE.invalidate()
                return SQLDeleteResult(deleted_count)

        async def delete_one(self, query):
            async with _CATALOG_DELETE_LOCK:
                deleted = 0
                for col in _mongo_collections:
                    if deleted:
                        break
                    res = await col.delete_one(query)
                    deleted += res.deleted_count
                if deleted:
                    _SEARCH_CACHE.invalidate()
                return SQLDeleteResult(deleted)

        async def drop(self):
            async with _CATALOG_DELETE_LOCK:
                await asyncio.gather(*[col.drop() for col in _mongo_collections])
                _SEARCH_CACHE.invalidate()

    class Media:
        collection = MongoMergedCollection()

        @staticmethod
        async def ensure_indexes():
            async def _create_idx(col, spec):
                try:
                    await col.create_index(spec)
                except OperationFailure as exc:
                    # A full cluster rejects writes, indexes included. Startup
                    # must survive that: searches still work without the index.
                    if is_storage_full(exc):
                        logger.error(
                            "MongoDB is out of space on %s.%s: skipping index creation. "
                            "Writes stay blocked until space is freed (drop the text "
                            "index from /migrate or /deletext).",
                            col.database.name, col.name,
                        )
                        return
                    # Some providers can return stale/invalid options for existing
                    # indexes (especially around implicit _id index metadata).
                    # Do not crash bot startup for non-fatal index option issues.
                    if getattr(exc, 'code', None) == 197 or 'InvalidIndexSpecificationOption' in str(exc):
                        logger.warning("Skipping incompatible index option on %s: %s", col.name, exc)
                        return
                    raise

            tasks = []
            for col in _mongo_collections:
                # The {file_name: 1} b-tree cannot serve the word-boundary regex
                # the search builds, so it is only read by nothing. Keep it off
                # by default; existing installs can reclaim it with /storage.
                if MONGO_FILE_NAME_INDEX:
                    tasks.append(_create_idx(col, [('file_name', 1)]))
                tasks.append(_create_idx(col, [('created_at', -1)]))
            await asyncio.gather(*tasks)

        @staticmethod
        def start_text_index_build():
            """Build the optional text index without holding up bot startup.

            MongoDB indexes the existing names itself, so there is nothing to
            backfill. The build can take a long time on a large catalog, and
            searches simply keep using the regex path until it is ready.
            """
            async def build(col):
                try:
                    try:
                        total = await col.estimated_document_count()
                    except Exception:
                        total = 'unknown'
                    logger.info(
                        "Building text index %r on %s (%s documents); set "
                        "MONGO_TEXT_SEARCH=false to keep the regex-only path",
                        MONGO_TEXT_INDEX or DEFAULT_TEXT_INDEX, col.name, total,
                    )
                    await col.create_index(
                        [('file_name', 'text')],
                        name=MONGO_TEXT_INDEX or DEFAULT_TEXT_INDEX,
                    )
                    logger.info("Text index ready on %s", col.name)
                except OperationFailure as exc:
                    # One text index per collection: an existing one is usable
                    # as-is, and the readiness check finds it by key.
                    logger.warning("Text index not created on %s: %s", col.name, exc)
                    if is_storage_full(exc):
                        _mark_shard_full(col, seconds=3600)
                        _remember_quota(col, exc)
                except Exception:
                    logger.exception("Text index build failed on %s", col.name)

            if not MONGO_TEXT_SEARCH:
                logger.info("MONGO_TEXT_SEARCH is off: no text index is built")
                return

            async def build_all():
                """One database at a time: on a free instance several builds at
                once compete for the same CPU and stall each other, and a
                database that is nearly full should not be touched at all."""
                targets = [col for col in list(_mongo_collections)
                           if _shard_full_until.get(id(col), 0) <= time.monotonic()]
                for position, col in enumerate(targets):
                    if position:
                        await asyncio.sleep(2)   # do not build two at once
                    await build(col)

            task = asyncio.get_running_loop().create_task(build_all())
            _BACKGROUND_TASKS.add(task)
            task.add_done_callback(_BACKGROUND_TASKS.discard)

        @staticmethod
        async def storage_report(sample=None):
            from database import storage

            if sample is None:
                return await storage.report(_mongo_collections)
            return await storage.report(_mongo_collections, sample=sample)

        @staticmethod
        async def storage_drop_unused_index():
            from database import storage

            return await storage.drop_unused_index(_mongo_collections)

        @staticmethod
        async def storage_strip_captions():
            from database import storage

            return await storage.strip_captions(_mongo_collections)

        @staticmethod
        async def count_documents(query=None):
            q = query or {}
            if MONGO_SHARD_COUNT == 1:
                return await _mongo_collections[0].count_documents(q)
            counts = await asyncio.gather(*[col.count_documents(q) for col in _mongo_collections])
            return sum(counts)

        @staticmethod
        def find(query=None):
            return MongoUnionCursor(query=query)

    def _target_shard(file_id: str):
        return int(hashlib.md5(file_id.encode('utf-8')).hexdigest(), 16) % len(_mongo_collections)

    def _target_collection(file_id: str):
        """Where a file is looked up: deterministic, straight from its id."""
        return _mongo_collections[_target_shard(file_id)]

    def _next_write_collection():
        """New files are spread one by one, skipping a database known to be full.

        Round-robin keeps the databases level; a database that rejected a write
        because it is over its quota is skipped for a while instead of costing a
        failed round trip on every third upload.
        """
        if len(_mongo_collections) == 1:
            return _mongo_collections[0]
        now = time.monotonic()
        usable = [col for col in _mongo_collections
                  if _shard_full_until.get(id(col), 0) <= now]
        if not usable:
            return _mongo_collections[next(_write_rotation) % len(_mongo_collections)]
        return usable[next(_write_rotation) % len(usable)]

else:
    def _load_docs_sync(query=None):
        with store.begin() as conn:
            rows = conn.execute(text("SELECT file_id, file_name, file_size, file_type, mime_type, caption, created_at FROM media")).fetchall()
        docs = (_sql_row_to_doc(row) for row in rows)
        return [doc for doc in docs if _match_filter(doc, query or {})]

    def _count_sql_media(query):
        with store.begin() as conn:
            if not query:
                return int(conn.execute(text("SELECT COUNT(*) FROM media")).scalar())

            # Keep Python's exact regex semantics for /deletefiles previews;
            # stream only filenames for that query instead of loading rows.
            if query.keys() == {'file_name'}:
                rows = conn.execution_options(yield_per=1000).execute(text("SELECT file_name FROM media"))
                return sum(_match_filter({'file_name': row[0]}, query) for row in rows)

            rows = conn.execution_options(yield_per=1000).execute(text(
                "SELECT file_id, file_name, file_size, file_type, mime_type, caption, created_at FROM media"
            ))
            return sum(_match_filter(_sql_row_to_doc(row), query) for row in rows)

    class Media:
        collection = SQLMediaCollection()

        @staticmethod
        async def ensure_indexes():
            return

        @staticmethod
        async def count_documents(query=None):
            return await _run_sql_read(_count_sql_media, query)

        @staticmethod
        def find(query=None):
            return SQLCursor(_load_docs_sync(query))


_QUOTA = re.compile(r'using\s+([\d.]+)\s*MB\s+of\s+([\d.]+)\s*MB', re.IGNORECASE)
_shard_limits = {}     # id(collection) -> the size Atlas reported for it


def _remember_quota(collection, exc):
    """Keep the "using 520 MB of 512 MB" figure Atlas reports."""
    match = _QUOTA.search(str(exc))
    if match:
        _shard_limits[id(collection)] = int(float(match.group(2)) * 1024 * 1024)


def shard_limit(collection, default=536870912):
    return _shard_limits.get(id(collection), default)


def _mark_shard_full(collection, seconds=900):
    """Skip a database that is over its quota for a while, then try again."""
    _shard_full_until[id(collection)] = time.monotonic() + seconds


async def _save_on_another_shard(doc, full):
    """Store a document on a database that still accepts writes."""
    now = time.monotonic()
    for collection in _mongo_collections:
        if collection is full or _shard_full_until.get(id(collection), 0) > now:
            continue
        try:
            await collection.insert_one(doc)
            logger.warning('Saved a file to another media database because one is full')
            return 'saved'
        except DuplicateKeyError:
            return 'duplicate'
        except Exception as exc:
            if is_storage_full(exc):
                _mark_shard_full(collection)
                continue
            logger.exception('Could not save the file on a fallback database')
            return 'failed'
    return 'failed'


async def save_file(media):
    """Save file in database"""

    # TODO: Find better way to get same file_id for same media to avoid duplicates
    file_id = normalize_file_id(media.file_id)
    file_name = re.sub(r"(_|\-|\.|\+)", " ", str(media.file_name))

    if USE_MONGO:
        doc = {
            '_id': file_id,
            'file_name': file_name,
            'file_size': media.file_size,
            'file_type': media.file_type,
            'mime_type': media.mime_type,
            'caption': media.caption.html if media.caption else None,
            'created_at': time.time(),
        }
        target = _next_write_collection()
        try:
            await target.insert_one(doc)
        except DuplicateKeyError:
            logger.warning(f'{getattr(media, "file_name", "NO_FILE")} is already saved in database')
            return False, 0
        except Exception as exc:
            if not is_storage_full(exc):
                logger.exception('Error occurred while saving file in database')
                return False, 2
            _mark_shard_full(target)
            logger.error('A media database is full; saving this file elsewhere')
            stored = await _save_on_another_shard(doc, target)
            if stored == 'duplicate':
                return False, 0
            if stored == 'failed':
                logger.error('Every media database is full: %s was not saved',
                             getattr(media, 'file_name', 'NO_FILE'))
                return False, 2
        # Inserts only add a file, so pages with results stay valid for their
        # TTL (flushing them here made every search a cache miss while
        # indexing). Only "nothing found" pages can go stale, and those are
        # exactly what this drops.
        _SEARCH_CACHE.drop_empty()
        logger.info(f'{getattr(media, "file_name", "NO_FILE")} is saved to database')
        return True, 1

    with store.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM media WHERE file_id=:fid"), {"fid": file_id}).first()
        if exists:
            return False, 0
        conn.execute(
            text(
                "INSERT INTO media(file_id,file_name,file_size,file_type,mime_type,caption) "
                "VALUES (:fid,:fname,:fsize,:ftype,:mtype,:caption)"
            ),
            {
                "fid": file_id,
                "fname": file_name,
                "fsize": media.file_size,
                "ftype": media.file_type,
                "mtype": media.mime_type,
                "caption": media.caption.html if media.caption else None,
            },
        )
    # Same as the MongoDB path: pages with results stay cached, empty ones go.
    _SEARCH_CACHE.drop_empty()
    return True, 1


def encode_file_id(s: bytes) -> str:
    r = b""
    n = 0

    for i in s + bytes([22]) + bytes([4]):
        if i == 0:
            n += 1
        else:
            if n:
                r += b"\x00" + bytes([n])
                n = 0

            r += bytes([i])

    return base64.urlsafe_b64encode(r).decode().rstrip("=")


def normalize_file_id(new_file_id):
    """Keep the existing catalog ID format without storing a separate reference."""
    decoded = FileId.decode(new_file_id)
    return encode_file_id(
        pack(
            "<iiqq",
            int(decoded.file_type),
            decoded.dc_id,
            decoded.media_id,
            decoded.access_hash,
        )
    )


def _sql_row_to_doc(row):
    return SQLMediaDoc(
        dict(
            file_id=row[0],
            _id=row[0],
            file_name=row[1],
            file_size=row[2],
            file_type=row[3],
            mime_type=row[4],
            caption=row[5],
            created_at=row[6],
        )
    )


def _normalize_catalog_query(query):
    """Ignore special symbols in catalog searches: saved file names have
    separators/punctuation flattened (``O.M: Operation Mole`` is stored as
    ``O M Operation Mole...``), so queries must be flattened the same way
    or the literal punctuation in the regex can never match."""
    if not query:
        return query
    kept = []
    for char in str(query):
        if char == "_":
            kept.append(" ")
            continue
        # Keep letters/numbers/combining marks (e.g. Malayalam vowel signs
        # are category M, not \w — a [^\w] regex would split those words).
        if unicodedata.category(char)[0] in ("L", "N", "M") or char.isspace():
            kept.append(char)
        else:
            kept.append(" ")
    return re.sub(r"\s+", " ", "".join(kept)).strip()


def _build_mongo_search_filter(query, file_type=None):
    query = _normalize_catalog_query(query)
    if not query:
        raw_pattern = '.'
    elif ' ' not in query:
        boundary = r'[\.\+\-_\(\)\[\]\{\}\s]'
        raw_pattern = rf'(\b|{boundary}){re.escape(query)}(\b|{boundary})'
    else:
        raw_pattern = r'.*'.join(map(re.escape, query.split()))

    regex = re.compile(raw_pattern, flags=re.IGNORECASE)
    if USE_CAPTION_FILTER:
        search_filter = {'$or': [{'file_name': regex}, {'caption': regex}]}
    else:
        search_filter = {'file_name': regex}

    if file_type:
        search_filter['file_type'] = file_type
    return search_filter


async def get_search_results(
    query,
    file_type=None,
    max_results=10,
    offset=0,
    filter=False,
    fast=False,
    return_time=False,
    stats=None,
):
    """Return matching media files, next offset, total result count, and optionally elapsed time.

    Pass a dict as ``stats`` (admin/owner searches only) to receive a timing
    breakdown: ``cache`` hit/miss, ``backend`` (atlas/text/rust/mongo/sql/
    cache), and the millisecond spans ``db_ms``, ``filter_ms``, ``rust_ms``,
    ``text_ms``, ``mongo_ms``, ``atlas_ms`` and ``sql_ms``.
    ``stats=None`` costs nothing.
    """

    started_at = time.perf_counter()
    query = (query or '').strip()
    offset = max(int(offset or 0), 0)
    max_results = max(int(max_results or 0), 0)

    if max_results == 0:
        return _finish_search([], '', 0, started_at, return_time)

    if stats is not None:
        stats['cache'] = 'hit'

    async def _load():
        if stats is not None:
            stats['cache'] = 'miss'
        return await _load_search_results(query, file_type, max_results, offset, fast, stats)

    fetch_limit = max_results * _SEARCH_PREFIX_PAGES
    if fetch_limit <= _SEARCH_PREFIX_MAX_RESULTS and offset + max_results <= fetch_limit:
        async def _load_prefix():
            if stats is not None:
                stats['cache'] = 'miss'
            return await _load_search_results(query, file_type, fetch_limit, 0, fast, stats)

        prefix_key = (query.lower(), file_type, 'prefix', fetch_limit, bool(USE_CAPTION_FILTER), bool(USE_MONGO), fast)
        prefix_files, prefix_next, prefix_total = await _SEARCH_CACHE.get_or_load(prefix_key, _load_prefix)
        result = _slice_search_page(prefix_files, prefix_next, prefix_total, offset, max_results, fast)
    else:
        cache_key = (query.lower(), file_type, max_results, offset, bool(USE_CAPTION_FILTER), bool(USE_MONGO), fast)
        result = await _SEARCH_CACHE.get_or_load(cache_key, _load)
    if stats is not None:
        # A cache read never reaches a backend, so nothing set it: say so
        # instead of leaking 'backend unknown' into the admin profile line.
        if stats.get('cache') == 'hit':
            stats.setdefault('backend', 'cache')
        stats['db_ms'] = round((time.perf_counter() - started_at) * 1000, 1)
    return _finish_search(*result, started_at, return_time)


def _slice_search_page(files, next_offset, total_results, offset, max_results, fast):
    """Slice one page out of a cached prefix window.

    ``next_offset``/``total_results`` describe the whole prefix load. For fast
    searches the backend reports a synthetic total (page end + 1 when more
    results exist), so recompute it for the requested page the same way.
    """
    page = list(files[offset:offset + max_results])
    if fast:
        end = offset + max_results
        has_more = end < len(files) or (end == len(files) and next_offset not in ('', None))
        return page, end if has_more else '', offset + len(page) + (1 if has_more else 0)
    return page, offset + max_results if offset + max_results < total_results else '', total_results


def _search_sql(query, file_type, max_results, offset, fast):
    terms = [t for t in query.split() if t]
    where = []
    params = {"offset": offset, "limit": max_results}

    if file_type:
        where.append("file_type = :file_type")
        params["file_type"] = file_type

    if terms:
        term_sql = []
        for idx, term in enumerate(terms):
            key = f"term_{idx}"
            params[key] = f"%{term}%"
            if USE_CAPTION_FILTER:
                term_sql.append(f"(file_name ILIKE :{key} OR COALESCE(caption, '') ILIKE :{key})")
            else:
                term_sql.append(f"file_name ILIKE :{key}")
        where.append(" AND ".join(term_sql))

    where_clause = " AND ".join(where) if where else "TRUE"

    with store.begin() as conn:
        if fast:
            total_results = None
            params["limit"] = max_results + 1
        else:
            total_results = int(conn.execute(text(f"SELECT COUNT(*) FROM media WHERE {where_clause}"), params).scalar() or 0)
        rows = conn.execute(
            text(
                f"""
                SELECT file_id, file_name, file_size, file_type, mime_type, caption, created_at
                FROM media
                WHERE {where_clause}
                ORDER BY created_at DESC
                OFFSET :offset LIMIT :limit
                """
            ),
            params,
        ).fetchall()

    files = [_sql_row_to_doc(row) for row in rows]
    has_more = fast and len(files) > max_results
    if has_more:
        files = files[:max_results]

    next_offset = offset + max_results
    if fast:
        total_results = offset + len(files) + (1 if has_more else 0)
        if not has_more:
            next_offset = ''
    elif next_offset >= total_results:
        next_offset = ''
    return files, next_offset, total_results


async def _load_search_results(query, file_type, max_results, offset, fast, stats=None):
    # Flatten special symbols once for every backend (mongo regex, SQL,
    # atlas/text indexes): "O.M: Operation Mole" must match the saved
    # "O M Operation Mole ..." file names.
    query = _normalize_catalog_query(query)
    if not USE_MONGO:
        span = time.perf_counter()
        result = await _run_sql_read(_search_sql, query, file_type, max_results, offset, fast)
        if stats is not None:
            stats['backend'] = 'sql'
        _mark(stats, 'sql_ms', span)
        return result

    if _atlas_search is not None:
        span = time.perf_counter()
        indexed = await _atlas_search.search(query, file_type, offset, max_results, fast)
        _mark(stats, 'atlas_ms', span)
        if indexed is not None:
            if stats is not None:
                stats['backend'] = 'atlas'
            docs, next_offset, total_results = indexed
            return [_as_media_doc(doc) for doc in docs], next_offset, total_results

    span = time.perf_counter()
    try:
        search_filter = _build_mongo_search_filter(query, file_type=file_type)
    except Exception:
        return [], '', 0
    _mark(stats, 'filter_ms', span)

    if _text_search is not None:
        span = time.perf_counter()
        # The regex filter travels with the request: the text index only makes
        # finding those documents cheaper, it never decides the result set.
        indexed = await _text_search.search(
            query, file_type, offset, max_results, fast, name_filter=search_filter,
        )
        _mark(stats, 'text_ms', span)
        if indexed is not None:
            if stats is not None:
                stats['backend'] = 'text'
            docs, next_offset, total_results = indexed
            return [_as_media_doc(doc) for doc in docs], next_offset, total_results

    span = time.perf_counter()
    rust_result = await _rust_search.search(search_filter, offset, max_results, fast)
    _mark(stats, 'rust_ms', span)
    if rust_result is not None:
        if stats is not None:
            stats['backend'] = 'rust'
        docs, next_offset, total_results = rust_result
        return [_as_media_doc(doc) for doc in docs], next_offset, total_results

    if stats is not None:
        stats['backend'] = 'mongo'
    mongo_started = time.perf_counter()

    if MONGO_SHARD_COUNT == 1:
        col = _mongo_collections[0]
        docs_limit = max_results + 1 if fast else max_results
        docs_task = (
            col.find(search_filter, MEDIA_PROJECTION)
            .sort('created_at', -1)
            .skip(offset)
            .limit(docs_limit)
            .to_list(length=docs_limit)
        )
        if fast:
            docs = await docs_task
            has_more = len(docs) > max_results
            files = [_as_media_doc(d) for d in docs[:max_results]]
            total_results = offset + len(files) + (1 if has_more else 0)
            next_offset = offset + max_results if has_more else ''
        else:
            count_task = col.count_documents(search_filter)
            total_results, docs = await asyncio.gather(count_task, docs_task)
            next_offset = offset + max_results
            if next_offset >= total_results:
                next_offset = ''
            files = [_as_media_doc(d) for d in docs]
        _mark(stats, 'mongo_ms', mongo_started)
        return files, next_offset, total_results

    fetch_limit = offset + max_results + (1 if fast else 0)

    async def _fetch(col):
        return await (
            col.find(search_filter, MEDIA_PROJECTION)
            .sort('created_at', -1)
            .limit(fetch_limit)
            .to_list(length=fetch_limit)
        )

    fetch_task = asyncio.gather(*[_fetch(col) for col in _mongo_collections])
    if fast:
        parts = await fetch_task
        total_results = None
    else:
        count_task = asyncio.gather(*[col.count_documents(search_filter) for col in _mongo_collections])
        counts, parts = await asyncio.gather(count_task, fetch_task)
        total_results = sum(counts)

    sorted_docs = merge_shard_docs(parts)
    page_files = sorted_docs[offset:offset + max_results + (1 if fast else 0)]
    has_more = fast and len(page_files) > max_results
    files = [_as_media_doc(doc) for doc in page_files[:max_results]]

    next_offset = offset + max_results
    if fast:
        total_results = offset + len(files) + (1 if has_more else 0)
        if not has_more:
            next_offset = ''
    elif next_offset >= total_results:
        next_offset = ''

    _mark(stats, 'mongo_ms', mongo_started)
    return files, next_offset, total_results


def merge_shard_docs(parts):
    """Newest first, one row per file id.

    Two databases can hold the same file while a catalog copy is being checked
    (the old clusters are emptied separately), so the same ``_id`` is only shown
    once — no duplicated buttons, no wasted page slots.
    """
    merged, seen = [], set()
    for doc in sorted((doc for part in parts for doc in part),
                      key=lambda doc: doc.get('created_at', 0), reverse=True):
        identity = doc.get('_id')
        if identity in seen:
            continue
        seen.add(identity)
        merged.append(doc)
    return merged


def _get_file_details_sql(query):
    with store.begin() as conn:
        row = conn.execute(
            text(
                "SELECT file_id, file_name, file_size, file_type, mime_type, caption, created_at "
                "FROM media WHERE file_id=:file_id LIMIT 1"
            ),
            {"file_id": query},
        ).first()
    return [_sql_row_to_doc(row)] if row else []


async def get_file_details(query):
    if not USE_MONGO:
        return await _run_sql_read(_get_file_details_sql, query)

    search_filter = {'_id': query}
    if MONGO_SHARD_COUNT == 1:
        filedetails = await _mongo_collections[0].find(search_filter, MEDIA_PROJECTION).limit(1).to_list(length=1)
        return [_as_media_doc(filedetails[0])] if filedetails else []

    # New files are written in rotation, so any database may hold this one:
    # ask all of them at once instead of guessing and waiting twice.
    results = await asyncio.gather(
        *[col.find(search_filter, MEDIA_PROJECTION).limit(1).to_list(length=1)
          for col in _mongo_collections]
    )
    for filedetails in results:
        if filedetails:
            return [_as_media_doc(filedetails[0])]
    return []


async def get_movie_list(limit=20):
    if not USE_MONGO:
        with store.begin() as conn:
            rows = conn.execute(text("SELECT file_name FROM media ORDER BY created_at DESC LIMIT 300")).fetchall()
        results = []
        for row in rows:
            name = row[0] or ""
            if not re.search(r"(s\d{1,2}|season\s*\d+).*?(e\d{1,2}|episode\s*\d+)", name, re.I):
                results.append(name)
            if len(results) >= limit:
                break
        return results

    cursor = Media.find().sort("$natural", -1).limit(100)
    files = await cursor.to_list(length=100)
    results = []

    for file in files:
        name = getattr(file, "file_name", "")
        if not re.search(r"(s\d{1,2}|season\s*\d+).*?(e\d{1,2}|episode\s*\d+)", name, re.I):
            results.append(name)
        if len(results) >= limit:
            break
    return results


async def get_series_grouped(limit=30):
    if not USE_MONGO:
        with store.begin() as conn:
            rows = conn.execute(text("SELECT file_name FROM media ORDER BY created_at DESC LIMIT 500")).fetchall()
        grouped = defaultdict(list)

        for row in rows:
            name = row[0] or ""
            match = re.search(r"(.*?)(?:S\d{1,2}|Season\s*\d+).*?(?:E|Ep|Episode)?(\d{1,2})", name, re.I)
            if match:
                title = match.group(1).strip().title()
                episode = int(match.group(2))
                grouped[title].append(episode)
            if len(grouped) >= limit:
                break

        return {
            title: sorted(set(eps))[:10]
            for title, eps in grouped.items() if eps
        }

    cursor = Media.find().sort("$natural", -1).limit(150)
    files = await cursor.to_list(length=150)
    grouped = defaultdict(list)

    for file in files:
        name = getattr(file, "file_name", "")
        match = re.search(r"(.*?)(?:S\d{1,2}|Season\s*\d+).*?(?:E|Ep|Episode)?(\d{1,2})", name, re.I)
        if match:
            title = match.group(1).strip().title()
            episode = int(match.group(2))
            grouped[title].append(episode)

    return {
        title: sorted(set(eps))[:10]
        for title, eps in grouped.items() if eps
    }


def refresh_search_backends():
    """Rebuild the index-backed search paths over the current database list."""
    global _atlas_search, _text_search
    if MONGO_INDEXED_SEARCH and not USE_CAPTION_FILTER:
        _atlas_search = AtlasCatalogSearch(_mongo_collections, MONGO_SEARCH_INDEX)
    if MONGO_TEXT_SEARCH and not USE_CAPTION_FILTER:
        _text_search = TextCatalogSearch(_mongo_collections, MONGO_TEXT_INDEX)
    _SEARCH_CACHE.invalidate()


async def index_new_shard(collection, text_index=None):
    """Give a database added at runtime the indexes every search path expects.

    Without this a new database has no ``created_at`` index and no text index, so
    ``$text`` search disables itself for *all* databases and every query falls
    back to regex scans.
    """
    try:
        await collection.create_index([('created_at', -1)])
    except Exception:
        logger.exception("Could not index created_at on %s", collection.name)
    try:
        await collection.create_index([('file_name', 'text')],
                                      name=text_index or MONGO_TEXT_INDEX or DEFAULT_TEXT_INDEX)
        logger.info("Text index ready on %s", collection.name)
    except Exception as exc:
        logger.warning("Text index not created on %s: %s", collection.name, exc)
    refresh_search_backends()


def add_shard(uri, db_name=None):
    """Register a database an admin sent in chat as a copy **target**.

    It is deliberately not served from: searches and new files keep using the
    databases in the environment until the URLs are swapped there. The list lives
    in memory only — nothing is written to the bot's database, so a restart
    forgets a target and only the environment defines what the bot uses.

    Returns ``None`` when that database is already known.
    """
    from database.mongo_clients import mongo_client

    uri = (uri or '').strip()
    db_name = (db_name or DATABASE_NAME).strip()
    if not uri or (uri, db_name) in _shards:
        return None
    if any(entry['uri'] == uri and entry['db_name'] == db_name for entry in _staging):
        return None
    collection = mongo_client(uri)[db_name][COLLECTION_NAME]
    _staging.append({'uri': uri, 'db_name': db_name, 'collection': collection,
                     'files': False, 'bot_data': False})
    logger.info("Copy target added: %s/%s (%d staged)", uri.split('@')[-1].split('/')[0],
                db_name, len(_staging))
    return collection


def staging_collections():
    """Databases added from /migrate: copied into, never read from."""
    return tuple(entry['collection'] for entry in _staging)


def staging_entries():
    """The staging list itself: the panel keeps its progress flags in these dicts."""
    return _staging


def remove_shard(index):
    """Forget staging database ``index`` (1-based). Its data is untouched."""
    position = int(index) - 1
    if not 0 <= position < len(_staging):
        return None
    entry = _staging.pop(position)
    logger.info("Copy target removed: position %s (%d left)", index, len(_staging))
    return entry['collection']


def invalidate_search_cache():
    """Forget cached pages after a catalog move."""
    _SEARCH_CACHE.invalidate()


def mongo_collections():
    """The media collections in use (empty when the bot runs on SQL)."""
    return tuple(_mongo_collections)


async def database_geography():
    """Region + latency of every media database (for `/dbinfo`)."""
    if not USE_MONGO or not _mongo_collections:
        return []
    from database import db_info

    return await db_info.describe(_mongo_collections)


def _media_hook(name):
    hook = getattr(Media, name, None)
    return hook


async def storage_report(sample=None):
    """Per-database sizes. ``sample=0`` skips the caption sampling (/stats)."""
    hook = _media_hook('storage_report')
    return (await hook(sample)) if hook else []


async def storage_drop_unused_index():
    hook = _media_hook('storage_drop_unused_index')
    return (await hook()) if hook else None


async def drop_unused_indexes():
    """Free the space the indexes nobody reads cost, on every database.

    The ``file_name`` index can never serve the word-boundary regex search, and
    the text index is only kept when ``MONGO_TEXT_SEARCH`` asks for ``$text``
    search — without it searches use the regex path anyway. Documents are not
    touched: an index is rebuilt from the documents whenever it is needed.
    """
    from database import storage

    result = await storage.drop_unused_indexes(_mongo_collections,
                                              text=not MONGO_TEXT_SEARCH)
    if result.get('dropped'):
        logger.info("Dropped %s and freed %s bytes", ', '.join(result['dropped']),
                    result.get('freed') or 0)
        refresh_search_backends()
    return result


async def log_storage_summary():
    """One log line per media database, so Koyeb shows where the space went."""
    from database import storage

    def size(value):
        for unit, factor in (('GB', 1024 ** 3), ('MB', 1024 ** 2)):
            if value >= factor:
                return (f'{value / factor:.2f} GB' if unit == 'GB'
                        else f'{value / factor:.0f} MB')
        return f'{int(value)} B'

    try:
        rows = await storage.report(_mongo_collections, sample=0)
    except Exception:
        logger.exception("Could not read the media database sizes")
        return
    for row in rows:
        if row.get('error'):
            logger.warning("Media database %s: %s", row['label'], row['error'])
            continue
        used = (row.get('data') or 0) + sum((row.get('indexes') or {}).values())
        logger.info("Media database %s: %s files, %s used of 512 MB, %s free",
                    row['label'], f"{int(row.get('documents') or 0):,}", size(used),
                    size(max(536870912 - used, 0)))


async def storage_strip_captions():
    hook = _media_hook('storage_strip_captions')
    return (await hook()) if hook else None


def duplicate_cleanup_catalog():
    """Expose only the catalog operations needed by the admin maintenance job."""
    if not USE_MONGO or len(_mongo_collections) < 2:
        return None
    return tuple(_mongo_collections), _target_shard, _SEARCH_CACHE.invalidate, _CATALOG_DELETE_LOCK


def mongo_maintenance_collections():
    """Return Mongo media shards without materializing catalog records."""
    return tuple(_mongo_collections) if USE_MONGO else ()
