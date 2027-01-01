"""CMT-style plain-text group search regression tests.

The bot must work in groups without admin and without any command: users
just type a movie name ("Aot", "Kgf 2026"). Whether Telegram delivers that
plain text depends on BotFather Group Privacy / admin status, which
``group_plain_text_status`` / ``group_setup_notice`` model.
"""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class _Button:
    def __init__(self, text, **kwargs):
        self.text = text
        self.kwargs = kwargs


class _Markup:
    def __init__(self, rows):
        self.inline_keyboard = rows


class _FakeDB:
    async def get_auth_channels(self):
        return []

    async def get_invite_link(self, channel, purpose):
        return None

    async def save_invite_link(self, channel, purpose, link):
        return None


def load_utils():
    pyrogram = SimpleNamespace(
        enums=SimpleNamespace(
            ChatMemberStatus=SimpleNamespace(MEMBER="member", ADMINISTRATOR="admin", OWNER="owner"),
            ButtonStyle=SimpleNamespace(
                DEFAULT="default", PRIMARY="primary", SUCCESS="success", DANGER="danger"
            ),
        ),
        errors=SimpleNamespace(
            InputUserDeactivated=type("E", (Exception,), {}),
            UserNotParticipant=type("E", (Exception,), {}),
            FloodWait=type("E", (Exception,), {}),
            UserIsBlocked=type("E", (Exception,), {}),
            PeerIdInvalid=type("E", (Exception,), {}),
        ),
        types=SimpleNamespace(
            Message=object,
            InlineKeyboardButton=_Button,
            InlineKeyboardMarkup=_Markup,
        ),
    )
    stubs = {
        "pyrogram": pyrogram,
        "pyrogram.enums": pyrogram.enums,
        "pyrogram.errors": pyrogram.errors,
        "pyrogram.types": pyrogram.types,
        "info": SimpleNamespace(
            LONG_IMDB_DESCRIPTION=False,
            MAX_LIST_ELM=10,
            RANDOM_FSUB=False,
            REQUEST_FSUB_MODE=False,
        ),
        "database.users_chats_db": SimpleNamespace(db=_FakeDB()),
        "bs4": SimpleNamespace(BeautifulSoup=object),
        "requests": SimpleNamespace(),
        "imdb_client": SimpleNamespace(
            best_match=lambda *a, **k: None,
            search_titles=lambda *a, **k: None,
            title_details=lambda *a, **k: None,
        ),
    }
    spec = importlib.util.spec_from_file_location(
        "_test_plain_text_utils", ROOT / "utils.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


def load_script():
    spec = importlib.util.spec_from_file_location("script_plain_text", ROOT / "Script.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.script


class PlainTextGroupSearchTest(TestCase):
    def setUp(self):
        self.utils = load_utils()
        self.utils.temp.U_NAME = "ShobanaFilterBot"

    def test_plain_text_query_is_unchanged(self):
        # The CMT-style case: user just types the movie name, nothing to strip.
        self.assertEqual(self.utils.strip_bot_mention("Aot"), "Aot")
        self.assertEqual(self.utils.strip_bot_mention("Kgf 2026"), "Kgf 2026")

    def test_bot_mention_fallback_is_stripped(self):
        self.assertEqual(
            self.utils.strip_bot_mention("@ShobanaFilterBot Kgf 2026"),
            "Kgf 2026",
        )
        self.assertEqual(
            self.utils.strip_bot_mention("@shobanafilterbot @ShobanaFilterBot Leo"),
            "Leo",
        )
        # Mentions of other bots are left alone.
        self.assertEqual(self.utils.strip_bot_mention("@OtherBot Kgf"), "@OtherBot Kgf")

    def test_status_privacy_off_needs_no_admin(self):
        # can_read_all_group_messages=True is the CMTsearchbot setup.
        self.assertEqual(self.utils.group_plain_text_status(True, False), "ready")
        self.assertEqual(self.utils.group_plain_text_status(True, None), "ready")
        self.assertEqual(self.utils.group_plain_text_status(True, True), "ready")

    def test_status_admin_works_even_with_privacy_on(self):
        self.assertEqual(self.utils.group_plain_text_status(False, True), "ready")

    def test_status_privacy_on_and_not_admin_is_not_delivered(self):
        self.assertEqual(self.utils.group_plain_text_status(False, False), "privacy_on")

    def test_status_unknown_when_facts_missing(self):
        self.assertEqual(self.utils.group_plain_text_status(None, None), "unknown")
        self.assertEqual(self.utils.group_plain_text_status(False, None), "unknown")
        self.assertEqual(self.utils.group_plain_text_status(None, False), "unknown")

    def test_notice_ready_says_just_type_name_no_admin(self):
        notice = self.utils.group_setup_notice(True, False)
        self.assertIn("no admin needed", notice)
        self.assertIn("Just type a movie", notice)
        self.assertIn("<code>Aot</code>", notice)
        self.assertIn("No command", notice)

    def test_notice_privacy_on_explains_botfather_fix_and_rejoin(self):
        notice = self.utils.group_setup_notice(False, False)
        self.assertIn("Group Privacy", notice)
        self.assertIn("BotFather", notice)
        self.assertIn("Disable", notice)
        self.assertIn("remove me from this group and add me again", notice)
        self.assertIn("no command and no admin needed", notice)

    def test_notice_unknown_still_describes_plain_text_mode(self):
        notice = self.utils.group_setup_notice(None, None)
        self.assertIn("just type a movie", notice.lower())
        self.assertIn("no command needed", notice.lower())

    def test_privacy_state_defaults_to_unknown(self):
        self.assertIsNone(self.utils.temp.CAN_READ_ALL_GROUP_MESSAGES)

    def test_no_search_command_anywhere(self):
        # Regression: group search is plain-text only; there must be no
        # /search (or /find) command handler or BotFather menu entry.
        pm_filter_src = (ROOT / "plugins" / "pm_filter.py").read_text()
        self.assertNotIn('filters.command(["search"', pm_filter_src)
        self.assertNotIn("search_command", pm_filter_src)
        bot_src = (ROOT / "bot.py").read_text()
        self.assertNotIn('BotCommand("search"', bot_src)

    def test_help_text_describes_plain_text_without_admin(self):
        script = load_script()
        # START_TXT uses a fancy Unicode font for its first lines, so
        # normalise compatibility characters before checking ASCII words.
        import unicodedata

        start = unicodedata.normalize("NFKD", script.START_TXT)
        self.assertIn("BotFather", start)
        self.assertIn("Group Privacy", start)
        self.assertIn("no command needed", start)
        self.assertNotIn("promote me as admin", start.lower())
        help_pages = "\n".join(script.HELP_PAGES)
        self.assertIn("no command needed", help_pages)
        self.assertNotIn("/search", help_pages)
        self.assertNotIn("/search", script.EXTRAMOD_TXT)
