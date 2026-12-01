"""Persistent, cached global manual filters, independent of Telegram group IDs."""

import asyncio
import json
import re

from sqlalchemy import text

from database.mongo_clients import mongo_client
from database.search_cache import SearchCache
from info import DATABASE_NAME, DATABASE_URI

if DATABASE_URI:
    _collection = mongo_client(DATABASE_URI)[DATABASE_NAME]['global_filters']
else:
    from database.sql_store import store

    _collection = None

# Telegram never assigns group ID 0. This reuses PostgreSQL's existing table
# and primary key without changing any chat-specific records or schema.
_CACHE = SearchCache(ttl=30, capacity=1)


def _sql_load():
    with store.begin() as conn:
        return conn.execute(text(
            "SELECT text_key, reply_text, btn, file_id, alert FROM filters WHERE group_id=0"
        )).all()


async def _load():
    if _collection is not None:
        rows = [tuple(d.get(k) for k in ('_id', 'reply', 'buttons', 'file', 'alerts'))
                async for d in _collection.find()]
    else:
        rows = [(key, reply, json.loads(btn), fid, json.loads(alerts))
                for key, reply, btn, fid, alerts in await asyncio.to_thread(_sql_load)]
    # Match the same word boundaries as manual filters. Prefer longer triggers.
    rules = {key: (reply, buttons, fid, alerts) for key, reply, buttons, fid, alerts in rows}
    patterns = tuple((re.compile(r'(?<!\w)' + re.escape(key) + r'(?!\w)', re.I), key)
                     for key in sorted(rules, key=lambda key: (-len(key), key)))
    return rules, patterns


async def get_global_filters():
    return await _CACHE.get_or_load('rules', _load)


def _sql_save(key, reply, buttons, fid, alerts):
    with store.begin() as conn:
        conn.execute(text("""
            INSERT INTO filters (group_id, text_key, reply_text, btn, file_id, alert)
            VALUES (0, :key, :reply, :btn, :fid, :alerts)
            ON CONFLICT (group_id, text_key) DO UPDATE SET
                reply_text=EXCLUDED.reply_text, btn=EXCLUDED.btn,
                file_id=EXCLUDED.file_id, alert=EXCLUDED.alert
        """), {'key': key, 'reply': reply, 'btn': json.dumps(buttons), 'fid': fid, 'alerts': json.dumps(alerts)})


async def save_global_filter(key, reply, buttons, fid, alerts):
    if _collection is not None:
        await _collection.update_one({'_id': key}, {'$set': {
            'reply': reply, 'buttons': buttons, 'file': fid, 'alerts': alerts,
        }}, upsert=True)
    else:
        await asyncio.to_thread(_sql_save, key, reply, buttons, fid, alerts)
    _CACHE.invalidate()


def _sql_delete(key):
    with store.begin() as conn:
        return conn.execute(text('DELETE FROM filters WHERE group_id=0 AND text_key=:key'), {'key': key}).rowcount


async def delete_global_filter(key):
    if _collection is not None:
        deleted = (await _collection.delete_one({'_id': key})).deleted_count
    else:
        deleted = await asyncio.to_thread(_sql_delete, key)
    _CACHE.invalidate()
    return bool(deleted)
