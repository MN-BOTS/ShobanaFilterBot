"""File-delivery captions/buttons and colourful message layout regression tests."""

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


class _PlainButton:
    """Mimics old forks whose button constructor rejects ``style=``."""

    def __init__(self, text, **kwargs):
        if "style" in kwargs:
            raise TypeError("unexpected keyword argument 'style'")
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


def load_utils(button_cls=_Button):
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
            InlineKeyboardButton=button_cls,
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
        "_test_file_link_utils", ROOT / "utils.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class FileLinkButtonsTest(TestCase):
    def setUp(self):
        self.utils = load_utils()

    def test_styled_button_uses_enum_style_when_supported(self):
        button = self.utils.styled_button("Go", url="https://t.me/x", style="success")
        self.assertEqual(button.text, "Go")
        self.assertEqual(button.kwargs["url"], "https://t.me/x")
        self.assertEqual(button.kwargs["style"], "success")

    def test_styled_button_falls_back_without_style_support(self):
        utils = load_utils(button_cls=_PlainButton)
        button = utils.styled_button("Go", url="https://t.me/x", style="primary")
        self.assertEqual(button.text, "Go")
        self.assertEqual(button.kwargs, {"url": "https://t.me/x"})

    def test_file_link_buttons_layout_and_styles(self):
        markup = self.utils.file_link_buttons("https://t.me/+group2")
        rows = markup.inline_keyboard

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0].text, self.utils.OTT_UPDATE_CHANNEL_LABEL)
        self.assertEqual(rows[0][0].kwargs["url"], self.utils.OTT_UPDATE_CHANNEL_URL)
        self.assertEqual(rows[0][0].kwargs["style"], "primary")

        self.assertEqual(
            [(btn.text, btn.kwargs["url"], btn.kwargs["style"]) for btn in rows[1]],
            [
                (self.utils.MOVIE_GROUP_2_LABEL, "https://t.me/+group2", "success"),
                (self.utils.MOVIE_GROUP_1_LABEL, self.utils.MOVIE_GROUP_1_URL, "primary"),
            ],
        )

    def test_file_link_buttons_without_fixed_group_link(self):
        markup = self.utils.file_link_buttons(None)
        self.assertEqual(len(markup.inline_keyboard), 2)
        self.assertEqual(len(markup.inline_keyboard[1]), 1)
        self.assertEqual(markup.inline_keyboard[1][0].kwargs["url"], self.utils.MOVIE_GROUP_1_URL)

    def test_append_file_group_links_adds_blockquote(self):
        caption = self.utils.append_file_group_links("Movie.mkv", "https://t.me/+group2")
        self.assertIn("<blockquote>", caption)
        self.assertIn(self.utils.OTT_UPDATE_CHANNEL_URL, caption)
        self.assertIn("https://t.me/+group2", caption)
        self.assertIn(self.utils.MOVIE_GROUP_1_URL, caption)

    def test_append_file_group_links_respects_caption_limit_and_dedupes(self):
        long_caption = "x" * 5000
        caption = self.utils.append_file_group_links(long_caption, "https://t.me/+group2")
        self.assertLessEqual(len(caption), 1024)
        self.assertIn("</blockquote>", caption)
        self.assertEqual(
            self.utils.append_file_group_links(caption, "https://t.me/+group2"),
            caption,
        )


class MessageLayoutTest(TestCase):
    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("script_layout", ROOT / "Script.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cls.script = module.script

    def test_about_developer_is_google_search_hyperlink(self):
        self.assertIn(
            '<a href="https://www.google.com/search?q=musammiln">musammiln</a>',
            self.script.ABOUT_TXT,
        )
        self.assertIn("<blockquote>", self.script.ABOUT_TXT)
        self.assertIn("<blockquote expandable>", self.script.ABOUT_TXT)

    def test_start_help_and_source_use_normal_and_expandable_blockquotes(self):
        for text in (
            self.script.START_TXT,
            self.script.HELP_TXT,
            self.script.ABOUT_TXT,
            self.script.SOURCE_TXT,
        ):
            self.assertIn("<blockquote>", text)
            self.assertIn("<blockquote expandable>", text)
        self.assertIn("<blockquote expandable>", self.script.HELP_PAGES[0])

    def test_default_file_caption_uses_expandable_blockquote(self):
        caption = self.script.CUSTOM_FILE_CAPTION.format(
            file_name="Movie.mkv", file_size="1 GB", file_caption=""
        )
        self.assertIn("Movie.mkv", caption)
        self.assertIn("<blockquote expandable>", caption)
