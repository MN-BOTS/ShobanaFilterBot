import asyncio
import copy
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch


class FakeStore:
    def __init__(self):
        self.state = {}
        self.requests = set()
        self.prepared = 0

    async def prepare(self):
        self.prepared += 1

    async def get(self, key):
        return copy.deepcopy(self.state.get(key))

    async def put(self, key, value):
        self.state[key] = copy.deepcopy(value)

    async def count(self, channel):
        return sum(chat == channel for chat, _ in self.requests)

    async def has_request(self, channel, user):
        return (channel, user) in self.requests

    async def record(self, channel, user):
        if (channel, user) in self.requests:
            return False
        self.requests.add((channel, user))
        return True


def load_rotation():
    backend = ModuleType('database.random_fsub')
    backend.RandomFsubStore = FakeStore
    path = Path(__file__).resolve().parents[1] / 'random_fsub.py'
    spec = importlib.util.spec_from_file_location('_test_random_fsub', path)
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {'database.random_fsub': backend}):
        spec.loader.exec_module(mod)
    return mod


class RandomFsubTest(IsolatedAsyncioTestCase):
    async def test_fixed_first_credit_same_file_retry_and_next_file_rotates(self):
        module = load_rotation()
        service = module.rotation
        await service.change('fixed', -10001)
        await service.change('add', -10002, 10, 'a')
        await service.change('add', -10003, 10, 'b')
        with patch.object(module.random, 'choice', side_effect=lambda choices: choices[0]):
            opt = {'fixed_channels': [-10001]}
            self.assertEqual(await service.challenge(7, 'first', fixed_ok=False, **opt), (-10002, 'a'))
            self.assertEqual(await service.challenge(7, 'first', fixed_ok=True, **opt), (-10002, 'a'))
            self.assertFalse(await service.record_join_request(7, -10002, 'wrong-link', **opt))
            self.assertFalse(await service.record_join_request(8, -10002, 'a', **opt))
            self.assertTrue(await service.record_join_request(7, -10002, 'a', **opt))
            self.assertFalse(await service.record_join_request(7, -10002, 'a', **opt))
            self.assertIsNone(await service.challenge(7, 'first', fixed_ok=False, **opt))
            self.assertIsNone(await service.challenge(7, 'first', fixed_ok=True, **opt))
            # Restart and retain the completed file and earlier channel.
            service = module.Rotation(service.store)
            self.assertEqual(await service.fixed(), -10001)
            self.assertIsNone(await service.challenge(7, 'first', fixed_ok=True, **opt))
            self.assertEqual(await service.challenge(7, 'next', fixed_ok=True, **opt), (-10003, 'b'))
            self.assertEqual((await service.config())[1], {-10002: 1, -10003: 0})

    async def test_quota_competing_requests_and_pending_user_can_recheck(self):
        module = load_rotation()
        service = module.rotation
        await service.change('add', -10002, 1, 'a')
        for user in (7, 8):
            self.assertEqual(await service.challenge(user, 'file', fixed_ok=True, fixed_channels=[]), (-10002, 'a'))
        results = await asyncio.gather(*(service.record_join_request(user, -10002, 'a') for user in (7, 8)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual((await service.config())[1][-10002], 1)
        self.assertIsNone(await service.challenge(7, 'file', fixed_ok=True, fixed_channels=[]))
        self.assertIsNone(await service.challenge(9, 'file', fixed_ok=True, fixed_channels=[]))
        await service.change('add', -10003, 5, 'b')
        self.assertEqual(await service.challenge(8, 'file', fixed_ok=True, fixed_channels=[]), (-10003, 'b'))
        await service.change('limit', -10002, 2)
        self.assertIn(-10002, (await service.config())[1])

    async def test_existing_member_can_pass_without_counting_or_reusing_channel(self):
        service = load_rotation().rotation
        await service.change('add', -10002, 10, 'a')
        self.assertEqual(await service.challenge(7, 'file', fixed_ok=True, fixed_channels=[]), (-10002, 'a'))
        self.assertIsNone(await service.challenge(7, 'file', fixed_ok=True, fixed_channels=[], member=-10002))
        self.assertIsNone(await service.challenge(7, 'another', fixed_ok=True, fixed_channels=[]))
        self.assertEqual((await service.config())[1][-10002], 0)
        self.assertIsNone(await service.challenge(8, 'file', fixed_ok=True, fixed_channels=[-10002]))

    async def test_channel_without_limit_is_unlimited(self):
        service = load_rotation().rotation
        await service.change('add', -10002, None, 'a')
        for user in (7, 8, 9):
            self.assertEqual(
                await service.challenge(user, 'file', fixed_ok=True, fixed_channels=[]),
                (-10002, 'a'),
            )
            self.assertTrue(await service.record_join_request(user, -10002, 'a'))
        # No limit entered -> the channel never retires at a quota.
        self.assertEqual(
            await service.challenge(10, 'file', fixed_ok=True, fixed_channels=[]),
            (-10002, 'a'),
        )
        cfg, counts = await service.config()
        self.assertIsNone(cfg['pool']['-10002']['limit'])
        self.assertEqual(counts[-10002], 3)


class _FakeClient:
    @staticmethod
    def on_message(*args, **kwargs):
        return lambda func: func


class FakeRotation:
    def __init__(self):
        self.changes = []

    async def config(self):
        return {'fixed': None, 'pool': {}}, {}

    async def change(self, *args):
        self.changes.append(args)

    async def challenge(self, *args, **kwargs):
        return None


def load_randomfsub_plugin(rotation):
    pyrogram = SimpleNamespace(
        Client=_FakeClient,
        enums=SimpleNamespace(ParseMode=SimpleNamespace(DISABLED='disabled')),
        filters=MagicMock(),
    )
    stubs = {
        'pyrogram': pyrogram,
        'pyrogram.types': SimpleNamespace(
            InlineKeyboardButton=object, InlineKeyboardMarkup=object
        ),
        'info': SimpleNamespace(ADMINS=[1], RANDOM_FSUB=True),
        'random_fsub': SimpleNamespace(rotation=rotation),
        'utils': SimpleNamespace(
            create_invite_links=AsyncMock(return_value={}),
            get_fixed_fsub_channels=AsyncMock(return_value=[]),
            get_or_create_invite_link=AsyncMock(return_value='https://t.me/+req'),
            is_subscribed=AsyncMock(return_value=True),
            temp=SimpleNamespace(U_NAME='bot'),
            styled_button=lambda text, **kwargs: (text, kwargs),
        ),
    }
    path = Path(__file__).resolve().parents[1] / 'plugins' / 'random_fsub.py'
    spec = importlib.util.spec_from_file_location('_test_randomfsub_plugin', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class RandomFsubCommandTest(IsolatedAsyncioTestCase):
    async def test_add_without_limit_is_unlimited(self):
        rotation = FakeRotation()
        plugin = load_randomfsub_plugin(rotation)
        message = SimpleNamespace(
            text='/randomfsub add -100456', reply_text=AsyncMock()
        )

        await plugin.manage_rotation(object(), message)

        self.assertEqual(rotation.changes, [('add', -100456, None, 'https://t.me/+req')])

    async def test_add_with_limit_still_works(self):
        rotation = FakeRotation()
        plugin = load_randomfsub_plugin(rotation)
        message = SimpleNamespace(
            text='/randomfsub add -100456 10k', reply_text=AsyncMock()
        )

        await plugin.manage_rotation(object(), message)

        self.assertEqual(rotation.changes, [('add', -100456, 10000, 'https://t.me/+req')])

    async def test_limit_without_value_clears_to_unlimited(self):
        rotation = FakeRotation()
        plugin = load_randomfsub_plugin(rotation)
        message = SimpleNamespace(
            text='/randomfsub limit -100456', reply_text=AsyncMock()
        )

        await plugin.manage_rotation(object(), message)

        self.assertEqual(rotation.changes, [('limit', -100456, None, None)])
