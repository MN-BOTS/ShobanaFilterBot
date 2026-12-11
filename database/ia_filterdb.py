#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot
import logging
import os
from struct import pack
import re
import base64
import asyncio
import time
from pyrogram.file_id import FileId
from pymongo.errors import DuplicateKeyError, OperationFailure
from database.mongo_clients import mongo_client
import hashlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from database.atlas_search import AtlasCatalogSearch, MEDIA_PROJECTION
from database.search_cache import SearchCache
from database.text_search import (
    DEFAULT_INDEX_NAME as DEFAULT_TEXT_INDEX, TextCatalogSearch,
)
from sqlalchemy import text

from info import (
    DATABASE_URI, DATABASE_NAME, COLLECTION_NAME, USE_CAPTION_FILTER, SEARCH_CACHE_TTL,
    EMPTY_SEARCH_TTL,
    DATABASE_URI2, DATABASE_URI3, DATABASE_URI4, DATABASE_URI5,
    DATABASE_NAME2, DATABASE_NAME3, DATABASE_NAME4, DATABASE_NAME5,
    MONGO_INDEXED_SEARCH, MONGO_SEARCH_INDEX,
    MONGO_TEXT_SEARCH, MONGO_TEXT_INDEX,
)

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

_SEARCH_CACHE = SearchCache(
    ttl=SEARCH_CACHE_TTL,
    empty_ttl=EMPTY_SEARCH_TTL,
    is_empty=lambda page: not page[0],
)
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
_TEXT_INDEX_TASKS = set()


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
                    # Some providers can return stale/invalid options for existing
                    # indexes (especially around implicit _id index metadata).
                    # Do not crash bot startup for non-fatal index option issues.
                    if getattr(exc, 'code', None) == 197 or 'InvalidIndexSpecificationOption' in str(exc):
                        logger.warning("Skipping incompatible index option on %s: %s", col.name, exc)
                        return
                    raise

            tasks = []
            for col in _mongo_collections:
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
                except Exception:
                    logger.exception("Text index build failed on %s", col.name)

            for col in _mongo_collections:
                task = asyncio.get_running_loop().create_task(build(col))
                _TEXT_INDEX_TASKS.add(task)
                task.add_done_callback(_TEXT_INDEX_TASKS.discard)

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
        return _mongo_collections[_target_shard(file_id)]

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
        try:
            await _target_collection(file_id).insert_one(doc)
            # Inserts only add a file, so pages with results stay valid for their
            # TTL (flushing them here made every search a cache miss while
            # indexing). Only "nothing found" pages can go stale, and those are
            # exactly what this drops.
            _SEARCH_CACHE.drop_empty()
        except DuplicateKeyError:
            logger.warning(f'{getattr(media, "file_name", "NO_FILE")} is already saved in database')
            return False, 0
        except Exception:
            logger.exception('Error occurred while saving file in database')
            return False, 2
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


def _build_mongo_search_filter(query, file_type=None):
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
    breakdown: ``cache`` hit/miss, ``backend`` (atlas/text/rust/mongo/sql/cache),
    and the millisecond spans ``db_ms``, ``filter_ms``, ``rust_ms``, ``text_ms``,
    ``mongo_ms``, ``atlas_ms`` and ``sql_ms``. ``stats=None`` costs nothing.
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

    cache_key = (query.lower(), file_type, max_results, offset, bool(USE_CAPTION_FILTER), bool(USE_MONGO), fast)
    result = await _SEARCH_CACHE.get_or_load(cache_key, _load)
    if stats is not None:
        # A cache read never reaches a backend, so nothing set it: say so
        # instead of leaking 'backend unknown' into the admin profile line.
        if stats.get('cache') == 'hit':
            stats.setdefault('backend', 'cache')
        stats['db_ms'] = round((time.perf_counter() - started_at) * 1000, 1)
    return _finish_search(*result, started_at, return_time)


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

    sorted_docs = sorted((doc for part in parts for doc in part),
                         key=lambda doc: doc.get('created_at', 0), reverse=True)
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

    primary_col = _target_collection(query)
    filedetails = await primary_col.find(search_filter, MEDIA_PROJECTION).limit(1).to_list(length=1)
    if filedetails:
        return [_as_media_doc(filedetails[0])]

    fallback_cols = [col for col in _mongo_collections if col is not primary_col]
    fallback_results = await asyncio.gather(
        *[col.find(search_filter, MEDIA_PROJECTION).limit(1).to_list(length=1) for col in fallback_cols]
    )
    for filedetails in fallback_results:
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


def duplicate_cleanup_catalog():
    """Expose only the catalog operations needed by the admin maintenance job."""
    if not USE_MONGO or len(_mongo_collections) < 2:
        return None
    return tuple(_mongo_collections), _target_shard, _SEARCH_CACHE.invalidate, _CATALOG_DELETE_LOCK


def mongo_maintenance_collections():
    """Return Mongo media shards without materializing catalog records."""
    return tuple(_mongo_collections) if USE_MONGO else ()
