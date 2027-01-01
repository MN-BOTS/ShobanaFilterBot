"""Fixed-first, per-user rotation for catalog file delivery."""

import asyncio
import copy
import hashlib
import random

from database.random_fsub import RandomFsubStore

MAX_CHANNELS = 24


def _has_capacity(count, limit) -> bool:
    """A channel without a limit (limit is None) never retires."""
    return limit is None or count < limit


def _is_limit_reached(count, limit) -> bool:
    return limit is not None and count >= limit


class Rotation:
    def __init__(self, store):
        self.store = store
        self._lock = asyncio.Lock()
        self._config = None
        self._counts = {}
        self._ready = False

    async def _load(self):
        if not self._ready:
            await self.store.prepare()
            self._ready = True
        if self._config is None:
            self._config = await self.store.get('config') or {'fixed': None, 'pool': {}}
        return self._config

    async def fixed(self):
        if self._config is not None:
            return self._config['fixed']
        async with self._lock:
            return (await self._load())['fixed']

    async def config(self):
        async with self._lock:
            cfg = await self._load()
            return copy.deepcopy(cfg), {int(cid): await self._count(int(cid)) for cid in cfg['pool']}

    async def change(self, action, channel=None, limit=None, link=None):
        async with self._lock:
            cfg = copy.deepcopy(await self._load())
            pool = cfg['pool']
            key = str(channel)
            if action == 'fixed':
                if key in pool:
                    raise ValueError('Remove this channel from the rotating pool first.')
                cfg['fixed'] = channel
            elif action == 'add':
                if channel == cfg['fixed']:
                    raise ValueError('The fixed channel cannot also be in the rotating pool.')
                if key not in pool and len(pool) >= MAX_CHANNELS:
                    raise ValueError(f'The pool supports up to {MAX_CHANNELS} channels.')
                pool[key] = {'limit': limit, 'link': link}
            elif key not in pool:
                raise ValueError('This channel is not in the rotating pool.')
            elif action == 'limit':
                pool[key]['limit'] = limit
            elif action == 'remove':
                del pool[key]
                self._counts.pop(channel, None)
            await self.store.put('config', cfg)
            self._config = cfg

    async def _count(self, channel):
        if channel not in self._counts:
            self._counts[channel] = await self.store.count(channel)
        return self._counts[channel]

    async def challenge(self, user, file_id, *, fixed_ok, fixed_channels, member=None):
        """Return (channel, URL), or no rotating requirement for this request."""
        async with self._lock:
            cfg = await self._load()
            pool = {int(cid): entry for cid, entry in cfg['pool'].items() if int(cid) not in fixed_channels}
            if not pool:
                return None
            key = f'user:{user}'
            state = await self.store.get(key) or {}
            fingerprint = hashlib.sha256(file_id.encode()).hexdigest()
            if state.get('last') == fingerprint:
                return None
            used = set(state.get('used', ())) & pool.keys()
            pending = state.get('pending')
            if pending in pool and pending not in used:
                # An already recorded request remains valid even when it filled the last slot.
                if await self.store.has_request(pending, user) or (
                    member == pending and _has_capacity(await self._count(pending), pool[pending].get('limit'))
                ):
                    if fixed_ok:
                        await self.store.put(key, {'last': fingerprint, 'used': sorted(used | {pending})})
                    return None
                if _has_capacity(await self._count(pending), pool[pending].get('limit')):
                    return pending, pool[pending]['link']
            choices = [cid for cid, entry in pool.items()
                       if cid not in used and _has_capacity(await self._count(cid), entry.get('limit'))]
            if not choices:
                return None
            channel = random.choice(choices)
            await self.store.put(key, {**state, 'pending': channel, 'used': sorted(used)})
            return channel, pool[channel]['link']

    async def record_join_request(self, user, channel, link, *, fixed_channels=()):
        async with self._lock:
            entry = (await self._load())['pool'].get(str(channel))
            if not entry or channel in fixed_channels or not link or entry['link'] != link:
                return False
            if _is_limit_reached(await self._count(channel), entry.get('limit')):
                return False
            state = await self.store.get(f'user:{user}')
            if not state or (state.get('pending') != channel and channel not in state.get('used', ())):
                return False
            try:
                inserted = await self.store.record(channel, user)
            except BaseException:
                # Recount after uncertain writes (e.g. timeout after commit).
                self._counts.pop(channel, None)
                raise
            if inserted:
                self._counts[channel] += 1
            return inserted


rotation = Rotation(RandomFsubStore())
