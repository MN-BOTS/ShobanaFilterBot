"""Storage for the opt-in rotating force-subscribe feature (primary DB only)."""

import asyncio
import copy
import json

from sqlalchemy import text

from database.mongo_clients import mongo_client
from info import DATABASE_NAME, DATABASE_URI

if DATABASE_URI:
    _db = mongo_client(DATABASE_URI)[DATABASE_NAME]
else:
    from database.sql_store import store

    _db = None


class RandomFsubStore:
    async def prepare(self):
        if _db is not None:
            await _db.random_fsub_requests.create_index('channel')
        else:
            await self._sql('''CREATE TABLE IF NOT EXISTS random_fsub_state
                              (key TEXT PRIMARY KEY, value_json TEXT NOT NULL)''')
            await self._sql('''CREATE TABLE IF NOT EXISTS random_fsub_requests
                              (channel BIGINT, user_id BIGINT, PRIMARY KEY (channel, user_id))''')

    @staticmethod
    async def _sql(statement, params=None, *, scalar=False):
        def run():
            with store.begin() as conn:
                result = conn.execute(text(statement), params or {})
                return result.scalar() if scalar else result.rowcount
        return await asyncio.to_thread(run)

    async def get(self, key):
        if _db is not None:
            row = await _db.random_fsub_state.find_one({'_id': key}, {'_id': 0, 'value': 1})
            return row['value'] if row else None
        raw = await self._sql('SELECT value_json FROM random_fsub_state WHERE key=:key', {'key': key}, scalar=True)
        return json.loads(raw) if raw is not None else None

    async def put(self, key, value):
        if _db is not None:
            await _db.random_fsub_state.update_one({'_id': key}, {'$set': {'value': copy.deepcopy(value)}}, upsert=True)
        else:
            await self._sql('''INSERT INTO random_fsub_state (key, value_json) VALUES (:key, :value)
                               ON CONFLICT (key) DO UPDATE SET value_json=EXCLUDED.value_json''',
                            {'key': key, 'value': json.dumps(value)})

    async def count(self, channel):
        if _db is not None:
            return await _db.random_fsub_requests.count_documents({'channel': channel})
        return await self._sql('SELECT COUNT(*) FROM random_fsub_requests WHERE channel=:channel',
                               {'channel': channel}, scalar=True)

    async def has_request(self, channel, user):
        if _db is not None:
            return bool(await _db.random_fsub_requests.find_one({'_id': f'{channel}:{user}'}, {'_id': 1}))
        return bool(await self._sql('SELECT 1 FROM random_fsub_requests WHERE channel=:channel AND user_id=:user',
                                    {'channel': channel, 'user': user}, scalar=True))

    async def record(self, channel, user):
        if _db is not None:
            result = await _db.random_fsub_requests.update_one({'_id': f'{channel}:{user}'},
                        {'$setOnInsert': {'channel': channel}}, upsert=True)
            return result.upserted_id is not None
        return bool(await self._sql('''INSERT INTO random_fsub_requests (channel, user_id) VALUES (:channel, :user)
                                       ON CONFLICT (channel, user_id) DO NOTHING''',
                                    {'channel': channel, 'user': user}))
