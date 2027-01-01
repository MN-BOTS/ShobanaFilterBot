"""Auto update posts must only announce releases not already in the bot DB.

Also covers the dynamic recent-release window (previous/current/next year),
which is computed from the date rather than a manually entered year.
"""

import asyncio
import importlib.util
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
CURRENT_YEAR = datetime.now(timezone.utc).year


class _Dummy:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


class _FakeClient:
    @staticmethod
    def on_message(*args, **kwargs):
        return lambda func: func

    @staticmethod
    def on_callback_query(*args, **kwargs):
        return lambda func: func


class FakeDB:
    def __init__(self):
        self.announced = []
        self.added = []
        self.ott = []
        self.update_chat_ids = []
        self.chats = []

    async def check_announced_key(self, key):
        return False

    async def add_announced_key(self, key):
        self.announced.append(key)

    async def add_daily_added(self, title):
        self.added.append(title)

    async def get_daily_added(self):
        return list(self.added)

    async def add_ott_added(self, title):
        self.ott.append(title)

    async def get_ott_added(self):
        return list(self.ott)

    async def clear_ott_added(self):
        self.ott = []

    async def get_all_chats(self):
        return list(self.chats)

    async def get_update_chat_ids(self):
        return list(self.update_chat_ids)

    async def add_pending_update(self, title):
        return None

    async def remove_pending_update(self, title):
        return None

    async def get_pending_updates(self):
        return []


def load_module():
    pyrogram = SimpleNamespace(
        Client=_FakeClient,
        filters=MagicMock(),
        enums=SimpleNamespace(ParseMode=SimpleNamespace(HTML="HTML")),
        types=SimpleNamespace(
            InlineKeyboardButton=_Dummy,
            InlineKeyboardMarkup=_Dummy,
        ),
    )
    stubs = {
        "pyrogram": pyrogram,
        "pyrogram.enums": pyrogram.enums,
        "pyrogram.types": pyrogram.types,
        "info": SimpleNamespace(ADMINS=[1]),
        "utils": SimpleNamespace(
            get_poster=AsyncMock(return_value=None),
            get_fixed_fsub_channels=AsyncMock(return_value=[-1002]),
            get_or_create_invite_link=AsyncMock(return_value="https://t.me/+fixedrequest"),
            styled_button=lambda text, **kwargs: _Dummy(text, **kwargs),
            temp=SimpleNamespace(BANNED_CHATS=[]),
            today_release_titles=lambda entries, limit=20: [e for e in (entries or []) if e][:limit],
            today_release_title=lambda entry: (str(entry).rsplit("|", 1)[-1].strip() or None) if entry else None,
            release_title_buttons=lambda titles, **kw: [[_Dummy(t) for t in titles]] if titles else [],
        ),
        "database.ia_filterdb": SimpleNamespace(
            get_search_results=AsyncMock(return_value=([], "", 0))
        ),
        "database.users_chats_db": SimpleNamespace(db=FakeDB()),
    }
    spec = importlib.util.spec_from_file_location(
        "_test_new_updates_availability", ROOT / "plugins" / "new_updates.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class NewUpdateAvailabilityTest(IsolatedAsyncioTestCase):
    def setUp(self):
        self.module = load_module()
        self.db = FakeDB()
        self.module.db = self.db

    def _patch_process(self, *, search_return=([], "", 0), search_side_effect=None, poster=None):
        mod = self.module
        if search_side_effect is not None:
            mod.get_search_results = AsyncMock(side_effect=search_side_effect)
        else:
            mod.get_search_results = AsyncMock(return_value=search_return)
        mod.get_poster = AsyncMock(return_value=poster)
        mod._build_update_message = AsyncMock(return_value=("text", object()))
        mod._send_to_channels = AsyncMock(return_value=1)
        return mod

    def test_recent_year_window_is_dynamic(self):
        mod = self.module
        self.assertEqual(
            mod._release_year_window(), (CURRENT_YEAR - 1, CURRENT_YEAR + 1)
        )
        self.assertTrue(mod._is_recent_release_year(str(CURRENT_YEAR - 1)))
        self.assertTrue(mod._is_recent_release_year(str(CURRENT_YEAR)))
        self.assertTrue(mod._is_recent_release_year(str(CURRENT_YEAR + 1)))
        self.assertFalse(mod._is_recent_release_year(str(CURRENT_YEAR - 2)))
        self.assertFalse(mod._is_recent_release_year(str(CURRENT_YEAR + 2)))
        self.assertTrue(mod._is_recent_release_year(None))
        self.assertTrue(mod._is_recent_release_year("N/A"))

    def test_same_release_matching_rejects_sequels_and_other_seasons(self):
        mod = self.module
        self.assertTrue(
            mod._is_same_catalog_release(
                "New Movie", str(CURRENT_YEAR), "1", None,
                "New Movie", str(CURRENT_YEAR), "1", "5",
            )
        )
        self.assertFalse(
            mod._is_same_catalog_release(
                "New Movie", str(CURRENT_YEAR), "1", None,
                "New Movie", str(CURRENT_YEAR), "2", "1",
            )
        )
        self.assertFalse(
            mod._is_same_catalog_release(
                "New Movie", str(CURRENT_YEAR), None, None,
                "New Movie 2", str(CURRENT_YEAR), None, None,
            )
        )
        self.assertFalse(
            mod._is_same_catalog_release(
                "New Movie", str(CURRENT_YEAR), None, None,
                "New Movie", str(CURRENT_YEAR), "1", "1",
            )
        )

    async def test_already_in_db_skips_before_imdb(self):
        doc = SimpleNamespace(
            file_id="existing-file",
            file_name=f"Already Movie {CURRENT_YEAR} 720p.mkv",
        )
        mod = self._patch_process(
            search_return=([doc], "", 1),
            poster={"title": "Already Movie", "year": str(CURRENT_YEAR)},
        )

        await mod._process_one_update(
            object(), f"Already Movie {CURRENT_YEAR} 1080p.mkv"
        )

        mod.get_poster.assert_not_awaited()
        mod._send_to_channels.assert_not_awaited()
        self.assertEqual(len(self.db.announced), 1)

    async def test_old_release_skips_after_imdb(self):
        mod = self._patch_process(
            poster={"title": "Old Movie", "year": str(CURRENT_YEAR - 5)}
        )

        await mod._process_one_update(
            object(), f"Old Movie {CURRENT_YEAR - 5} 1080p.mkv"
        )

        mod.get_poster.assert_awaited_once()
        mod._send_to_channels.assert_not_awaited()
        self.assertEqual(len(self.db.announced), 1)

    async def test_just_saved_file_is_excluded_and_new_title_announces(self):
        file_name = f"Brand New {CURRENT_YEAR} 1080p.mkv"
        self_doc = SimpleNamespace(file_id="cat-self", file_name=file_name)
        mod = self._patch_process(
            search_side_effect=[([self_doc], "", 1), ([], "", 0)],
            poster={"title": "Brand New", "year": str(CURRENT_YEAR)},
        )

        await mod._process_one_update(object(), file_name, exclude_file_id="cat-self")

        mod._send_to_channels.assert_awaited_once()

    async def test_individual_card_buttons_and_default_mode(self):
        self.assertEqual(self.module.CHANNEL_SEND_MODE, "individual")

        mod = self.module
        fixed_link = "https://t.me/+fixedrequest"
        mod.get_fixed_fsub_channels = AsyncMock(return_value=[-1002])
        mod.get_or_create_invite_link = AsyncMock(return_value=fixed_link)
        bot = SimpleNamespace(
            get_me=AsyncMock(return_value=SimpleNamespace(username="ShobanaBot"))
        )

        _text, markup = await mod._build_update_message(
            bot, {"title": "New Movie", "year": str(CURRENT_YEAR)}
        )

        rows = markup.args[0]
        self.assertEqual(len(rows), 2)

        # Row 1: Download button using the existing bot search deep link.
        self.assertEqual(len(rows[0]), 1)
        self.assertEqual(rows[0][0].args[0], "⬇️ Download")
        self.assertEqual(
            rows[0][0].kwargs["url"],
            "https://t.me/ShobanaBot?start=mntgx_New_Movie",
        )

        # Row 2: Movie Group 2 (fixed request link), then Movie Group 1.
        self.assertEqual(
            [(btn.args[0], btn.kwargs["url"]) for btn in rows[1]],
            [
                ("Movie Group 2", fixed_link),
                ("Movie Group 1", "https://t.me/+lDqwbJoxdv03ZDk0"),
            ],
        )
        mod.get_or_create_invite_link.assert_awaited_once_with(
            bot,
            -1002,
            "random_fsub:request",
            creates_join_request=True,
            name="Movie Group 2",
        )

    async def test_post_entry_queues_exclude_file_id(self):
        mod = self.module
        mod._update_queue = asyncio.Queue()
        mod._queue_consumer_started = True

        await mod.post_new_content_update(
            object(), "Movie.mkv", exclude_file_id="cat-1"
        )

        self.assertEqual(mod._update_queue.get_nowait(), ("Movie.mkv", "cat-1"))

    # ── OTT movie list: update channel + 100+-member groups, pinned if allowed ──

    def _ott_bot(self, sent_messages):
        bot = SimpleNamespace(
            send_message=AsyncMock(side_effect=list(sent_messages)),
            get_chat_members_count=AsyncMock(
                side_effect=lambda cid: {-2001: 150, -2002: 50}[cid]
            ),
        )
        return bot

    async def test_ott_list_sends_to_channel_and_big_groups_and_pins(self):
        mod = self.module
        self.db.added = ["Ramayana", "Crime 302"]
        self.db.update_chat_ids = [-1001]
        self.db.chats = [
            {"id": -2001},  # 150 members -> included
            {"id": -2002},  # 50 members -> excluded
            {"id": -1001},  # duplicate of update channel -> excluded
            {"id": 123},    # private id -> excluded
        ]
        channel_post = SimpleNamespace(pin=AsyncMock())
        group_post = SimpleNamespace(pin=AsyncMock(side_effect=Exception("no pin permission")))
        bot = self._ott_bot([channel_post, group_post])
        with patch.object(mod, "SEND_DELAY", 0):
            stats = await mod.send_ott_movie_list(bot)

        self.assertEqual(
            stats,
            {"titles": 2, "skipped_existing": 0, "channels_sent": 1, "groups_sent": 1, "pinned": 1},
        )
        sent_to = [call.args[0] for call in bot.send_message.await_args_list]
        self.assertEqual(sent_to, [-1001, -2001])
        channel_post.pin.assert_awaited_once()
        group_post.pin.assert_awaited_once()

    async def test_ott_list_skips_disabled_chats(self):
        mod = self.module
        self.db.added = ["Ramayana"]
        self.db.chats = [{"id": -2001}]
        mod.temp.BANNED_CHATS = [-2001]
        bot = self._ott_bot([])
        with patch.object(mod, "SEND_DELAY", 0):
            stats = await mod.send_ott_movie_list(bot)

        self.assertEqual(stats["groups_sent"], 0)
        bot.send_message.assert_not_awaited()
        bot.get_chat_members_count.assert_not_awaited()

    async def test_ott_list_empty_today_sends_nothing(self):
        mod = self.module
        self.db.added = []
        bot = self._ott_bot([])
        with patch.object(mod, "SEND_DELAY", 0):
            stats = await mod.send_ott_movie_list(bot)

        self.assertEqual(
            stats,
            {"titles": 0, "skipped_existing": 0, "channels_sent": 0, "groups_sent": 0, "pinned": 0},
        )
        bot.send_message.assert_not_awaited()

    async def test_ottlist_command_refused_in_grouped_mode(self):
        mod = self.module
        bot = SimpleNamespace(send_message=AsyncMock())
        message = SimpleNamespace(reply=AsyncMock())
        with patch.object(mod, "CHANNEL_SEND_MODE", "grouped"):
            await mod.ottlist_cmd(bot, message)

        bot.send_message.assert_not_awaited()
        text = message.reply.await_args.args[0]
        self.assertIn("individual", text)
        self.assertIn("grouped/manual", text)

    async def test_send_to_channels_snapshots_ott_only_when_new(self):
        mod = self.module
        bot = SimpleNamespace(send_message=AsyncMock())
        await mod._send_to_channels(
            bot, "text", object(), "New Movie", "key-new",
            list_entry="New Movie (2026)", is_new_release=True,
        )
        await mod._send_to_channels(
            bot, "text", object(), "Old Movie", "key-old",
            list_entry="Old Movie (2020)",
        )

        today = datetime.now(timezone.utc).date().isoformat()
        self.assertEqual(self.db.ott, [f"{today}|New Movie (2026)"])
        # Daily list still records both (existing /getlist behaviour).
        self.assertEqual(self.db.added, ["New Movie (2026)", "Old Movie (2020)"])

    async def test_ott_list_only_actually_new_titles(self):
        mod = self.module
        self.db.added = ["Old Movie (2020)", "New Movie (2026)", "Legacy Movie (2026)"]
        self.db.update_chat_ids = [-1001]
        self.db.chats = []
        now_ts = datetime.now(timezone.utc).timestamp()
        docs = {
            "Old": [SimpleNamespace(
                file_id="old1", file_name="Old Movie 2020 1080p WEB-DL.mkv",
                created_at=1577836800.0,  # 2020-01-01: existed long before today
            )],
            "New": [SimpleNamespace(
                file_id="new1", file_name="New Movie 2026 1080p WEB-DL.mkv",
                created_at=now_ts,  # added today
            )],
            "Legacy": [SimpleNamespace(
                file_id="leg1", file_name="Legacy Movie 2026 720p.mkv",
                # no created_at at all -> fail open, include
            )],
        }

        async def fake_search(query, **kwargs):
            for key, found in docs.items():
                if query.startswith(key):
                    return found, "", len(found)
            return [], "", 0

        channel_post = SimpleNamespace(pin=AsyncMock())
        bot = self._ott_bot([channel_post])
        with patch.object(mod, "SEND_DELAY", 0), \
             patch.object(mod, "get_search_results", AsyncMock(side_effect=fake_search)):
            stats = await mod.send_ott_movie_list(bot)

        self.assertEqual(stats["titles"], 2)
        self.assertEqual(stats["skipped_existing"], 1)
        self.assertEqual(stats["channels_sent"], 1)
        markup_rows = bot.send_message.await_args.kwargs["reply_markup"].args[0]
        sent_titles = [btn.args[0] for row in markup_rows for btn in row]
        self.assertEqual(sent_titles, ["New Movie (2026)", "Legacy Movie (2026)"])
