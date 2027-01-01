import asyncio
import logging
import time

from database.mongo_clients import mongo_client
from pyrogram import enums
from sqlalchemy import text

from info import DATABASE_NAME, DATABASE_URI

logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)

USE_MONGO = bool(DATABASE_URI)

if not USE_MONGO:
    from database.sql_store import store

if USE_MONGO:
    myclient = mongo_client(DATABASE_URI)
    mydb = myclient[DATABASE_NAME]

# Manual-filter keyword lists are read on every group message, so keep them in
# memory. Every mutator invalidates the affected group; the TTL is only a
# safety net for a missed invalidation.
_FILTERS_TTL = 60.0
_FILTERS_CACHE = {}  # group_id -> (expiry, [keywords])


def invalidate_filters_cache(group_id=None):
    if group_id is None:
        _FILTERS_CACHE.clear()
    else:
        _FILTERS_CACHE.pop(group_id, None)


async def add_filter(grp_id, text_key, reply_text, btn, file, alert):
    if USE_MONGO:
        mycol = mydb[str(grp_id)]
        data = {'text': str(text_key), 'reply': str(reply_text), 'btn': str(btn), 'file': str(file), 'alert': str(alert)}
        await mycol.update_one({'text': str(text_key)}, {"$set": data}, upsert=True)
        invalidate_filters_cache(grp_id)
        return

    with store.begin() as conn:
        exists = conn.execute(text("SELECT 1 FROM filters WHERE group_id=:g AND text_key=:t"), {"g": grp_id, "t": str(text_key)}).first()
        params = {"g": grp_id, "t": str(text_key), "r": str(reply_text), "b": str(btn), "f": str(file), "a": str(alert)}
        if exists:
            conn.execute(text("UPDATE filters SET reply_text=:r, btn=:b, file_id=:f, alert=:a WHERE group_id=:g AND text_key=:t"), params)
        else:
            conn.execute(text("INSERT INTO filters(group_id, text_key, reply_text, btn, file_id, alert) VALUES (:g,:t,:r,:b,:f,:a)"), params)
    invalidate_filters_cache(grp_id)


async def find_filter(group_id, name):
    if USE_MONGO:
        mycol = mydb[str(group_id)]
        file = await mycol.find_one(
            {"text": name},
            {"_id": 0, "reply": 1, "btn": 1, "file": 1, "alert": 1},
        )
        if not file:
            return None, None, None, None
        return file.get('reply'), file.get('btn'), file.get('alert'), file.get('file')

    return await asyncio.to_thread(_sql_find_filter, group_id, name)


def _sql_find_filter(group_id, name):
    with store.begin() as conn:
        row = conn.execute(text("SELECT reply_text, btn, alert, file_id FROM filters WHERE group_id=:g AND text_key=:t"), {"g": group_id, "t": name}).first()
        return (row[0], row[1], row[2], row[3]) if row else (None, None, None, None)


async def get_filters(group_id):
    now = time.monotonic()
    cached = _FILTERS_CACHE.get(group_id)
    if cached is not None:
        expires_at, keywords = cached
        if expires_at >= now:
            return list(keywords)
        _FILTERS_CACHE.pop(group_id, None)

    if USE_MONGO:
        mycol = mydb[str(group_id)]
        keywords = [file['text'] async for file in mycol.find({}, {'_id': 0, 'text': 1})]
    else:
        keywords = await asyncio.to_thread(_sql_get_filters, group_id)

    keywords = list(keywords)
    _FILTERS_CACHE[group_id] = (now + _FILTERS_TTL, keywords)
    return list(keywords)


def _sql_get_filters(group_id):
    with store.begin() as conn:
        return [r[0] for r in conn.execute(text("SELECT text_key FROM filters WHERE group_id=:g"), {"g": group_id}).fetchall()]


async def delete_filter(message, text_key, group_id):
    if USE_MONGO:
        mycol = mydb[str(group_id)]
        myquery = {'text': text_key}
        result = await mycol.delete_one(myquery)
        if result.deleted_count == 1:
            await message.reply_text(f"'`{text_key}`'  deleted. I'll not respond to that filter anymore.", quote=True, parse_mode=enums.ParseMode.MARKDOWN)
        else:
            await message.reply_text("Couldn't find that filter!", quote=True)
        invalidate_filters_cache(group_id)
        return

    with store.begin() as conn:
        res = conn.execute(text("DELETE FROM filters WHERE group_id=:g AND text_key=:t"), {"g": group_id, "t": text_key})
    invalidate_filters_cache(group_id)
    if res.rowcount:
        await message.reply_text(f"'`{text_key}`'  deleted. I'll not respond to that filter anymore.", quote=True, parse_mode=enums.ParseMode.MARKDOWN)
    else:
        await message.reply_text("Couldn't find that filter!", quote=True)


async def del_all(message, group_id, title):
    if USE_MONGO:
        if str(group_id) not in await mydb.list_collection_names():
            await message.edit_text(f"Nothing to remove in {title}!")
            return
        await mydb[str(group_id)].drop()
        invalidate_filters_cache(group_id)
        await message.edit_text(f"All filters from {title} has been removed")
        return

    with store.begin() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM filters WHERE group_id=:g"), {"g": group_id}).scalar() or 0
        if count == 0:
            await message.edit_text(f"Nothing to remove in {title}!")
            return
        conn.execute(text("DELETE FROM filters WHERE group_id=:g"), {"g": group_id})
        invalidate_filters_cache(group_id)
        await message.edit_text(f"All filters from {title} has been removed")


async def count_filters(group_id):
    if USE_MONGO:
        mycol = mydb[str(group_id)]
        count = await mycol.count_documents({})
        return False if count == 0 else count

    with store.begin() as conn:
        count = int(conn.execute(text("SELECT COUNT(*) FROM filters WHERE group_id=:g"), {"g": group_id}).scalar() or 0)
        return False if count == 0 else count


async def filter_stats():
    if USE_MONGO:
        collections = await mydb.list_collection_names()
        if "CONNECTION" in collections:
            collections.remove("CONNECTION")
        counts = await asyncio.gather(
            *[mydb[collection].count_documents({}) for collection in collections]
        )
        return len(collections), sum(counts)

    with store.begin() as conn:
        totalcollections = int(conn.execute(text("SELECT COUNT(DISTINCT group_id) FROM filters")).scalar() or 0)
        totalcount = int(conn.execute(text("SELECT COUNT(*) FROM filters")).scalar() or 0)
        return totalcollections, totalcount
