"""No-result + OTT list regressions.

When a search finds nothing, the bot shows a "🚨 Report to Admin" button
that only the original requester can click, exactly once. Today's
releases are NOT on that message anymore: they are sent as a standalone
OTT list (same ``mntgx_`` DownloadNow deep link as new-update cards) to
the update channel + 100+-member groups by ``plugins/new_updates.py``,
individual mode only.
"""

import importlib.util
import sys
from datetime import date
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
        "_test_no_result_utils", ROOT / "utils.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


def load_script():
    spec = importlib.util.spec_from_file_location("script_no_result", ROOT / "Script.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.script


class DownloadNowUrlTest(TestCase):
    def setUp(self):
        self.utils = load_utils()
        self.utils.temp.U_NAME = "ShobanaFilterBot"

    def test_matches_new_update_card_download_link(self):
        # Same sanitisation + mntgx_ prefix as plugins/new_updates.py.
        self.assertEqual(
            self.utils.download_now_url("KGF Chapter 2 (2022)"),
            "https://t.me/ShobanaFilterBot?start=mntgx_KGF_Chapter_2_2022",
        )
        self.assertEqual(
            self.utils.download_now_url("Aot: Part 1!"),
            "https://t.me/ShobanaFilterBot?start=mntgx_Aot_Part_1",
        )

    def test_bot_name_argument_and_at_prefix(self):
        self.assertEqual(
            self.utils.download_now_url("Ramayana", bot_name="@OtherBot"),
            "https://t.me/OtherBot?start=mntgx_Ramayana",
        )

    def test_missing_username_or_title_returns_none(self):
        self.utils.temp.U_NAME = None
        self.assertIsNone(self.utils.download_now_url("Ramayana"))
        self.utils.temp.U_NAME = "ShobanaFilterBot"
        self.assertIsNone(self.utils.download_now_url(""))
        self.assertIsNone(self.utils.download_now_url("!!!"))

    def test_long_title_key_truncated_to_50(self):
        url = self.utils.download_now_url("Word " * 30)
        self.assertEqual(len(url.split("mntgx_")[1]), 50)


class TodayReleaseTitleTest(TestCase):
    def setUp(self):
        self.utils = load_utils()

    def test_formatted_movie_and_series_lines(self):
        self.assertEqual(
            self.utils.today_release_title("🎬 <b>KGF Chapter 2 (2022)</b> — Malayalam, Tamil | 1080P"),
            "KGF Chapter 2 (2022)",
        )
        self.assertEqual(
            self.utils.today_release_title("📺 <b>Blue Lock</b> — Ep 14 | Japanese | 1080P"),
            "Blue Lock",
        )

    def test_series_metadata_entry(self):
        self.assertEqual(
            self.utils.today_release_title(
                "##SERIES##blue lock##EP##3##LANG##Japanese##QUAL##1080P##TITLE##Blue Lock"
            ),
            "Blue Lock",
        )
        self.assertIsNone(self.utils.today_release_title("##SERIES##broken"))

    def test_today_release_title_strips_ott_date_prefix(self):
        self.assertEqual(
            self.utils.today_release_title("2026-12-31|🎬 <b>Ramayana (2026)</b> — Malayalam"),
            "Ramayana (2026)",
        )

    def test_plain_and_entity_titles(self):
        self.assertEqual(self.utils.today_release_title("Ramayana"), "Ramayana")
        self.assertEqual(
            self.utils.today_release_title("Tom &amp; Jerry (2021)"),
            "Tom & Jerry (2021)",
        )

    def test_raw_filename_cleaned_with_year(self):
        self.assertEqual(
            self.utils.today_release_title("Sathyavan.Savithri.2026.Malayalam.1080p.WEB-DL.mkv"),
            "Sathyavan Savithri (2026)",
        )

    def test_empty_entries(self):
        self.assertIsNone(self.utils.today_release_title(None))
        self.assertIsNone(self.utils.today_release_title(""))
        self.assertIsNone(self.utils.today_release_title("   "))

    def test_titles_deduped_case_insensitive_and_limited(self):
        entries = [
            "🎬 <b>Ramayana</b> — Malayalam",
            "ramayana",
            "Crime 302 (2026)",
            "Operation Mole",
            "extra",
        ]
        self.assertEqual(
            self.utils.today_release_titles(entries),
            ["Ramayana", "Crime 302 (2026)", "Operation Mole", "extra"],
        )
        self.assertEqual(
            self.utils.today_release_titles(entries, limit=2),
            ["Ramayana", "Crime 302 (2026)"],
        )
        self.assertEqual(self.utils.today_release_titles([]), [])
        self.assertEqual(self.utils.today_release_titles(None), [])


class ReportClaimTest(TestCase):
    def setUp(self):
        self.utils = load_utils()

    def test_claim_matrix_and_one_time_burn(self):
        store = {"tok": {"requester_id": 42, "query": "Aot", "reported": False}}

        status, _ = self.utils.claim_no_result_report(store, "missing", 42)
        self.assertEqual(status, "not_found")

        status, record = self.utils.claim_no_result_report(store, "tok", 7)
        self.assertEqual(status, "not_requester")
        self.assertFalse(record["reported"])

        status, record = self.utils.claim_no_result_report(store, "tok", 42)
        self.assertEqual(status, "ok")

        self.utils.mark_no_result_reported(store, "tok")
        self.assertTrue(store["tok"]["reported"])

        status, _ = self.utils.claim_no_result_report(store, "tok", 42)
        self.assertEqual(status, "already_reported")

        # A stranger still gets not_requester (requester check comes first).
        status, _ = self.utils.claim_no_result_report(store, "tok", 7)
        self.assertEqual(status, "not_requester")

    def test_mark_unknown_token_is_noop(self):
        store = {}
        self.assertIsNone(self.utils.mark_no_result_reported(store, "tok"))
        self.assertEqual(store, {})

    def test_empty_store_never_ok(self):
        status, record = self.utils.claim_no_result_report(
            {}, "tok", 42
        )
        self.assertEqual(status, "not_found")
        self.assertIsNone(record)


class NoResultWiringTest(TestCase):
    def test_script_texts_improved_and_no_bugs_instruction(self):
        script = load_script()
        self.assertIn("{query}", script.SPOLL_NOT_FND)
        self.assertIn("No results found", script.SPOLL_NOT_FND)
        self.assertIn("Report to Admin", script.SPOLL_NOT_FND)
        self.assertNotIn("/bugs", script.SPOLL_NOT_FND)
        self.assertEqual(script.MOV_NT_FND, script.SPOLL_NOT_FND)
        self.assertEqual(script.NO_RESULT_TXT, script.SPOLL_NOT_FND)

    def test_pm_filter_wires_report_button_without_today_list(self):
        # The OTT/today list deliberately does NOT belong on the no-result
        # message anymore — it is sent separately by new_updates.py.
        src = (ROOT / "plugins" / "pm_filter.py").read_text()
        self.assertIn("🚨 Report to Admin", src)
        self.assertIn("_NO_RESULT_REPORTS", src)
        self.assertIn("norep_done", src)
        self.assertIn("Only the person who requested this movie can report it", src)
        self.assertIn("_send_no_result", src)
        self.assertIn("_notify_admins_of_report", src)
        self.assertIn("release_title_buttons", src)
        self.assertIn("shorten_button_label", src)
        self.assertNotIn("Today's new releases", src)
        self.assertNotIn("get_daily_added", src)
        # Get Right Spelling (row 1) + Google Search (row 2) + report gate.
        self.assertIn("✅ Get Right Spelling", src)
        self.assertIn("🔍 Google Search", src)
        self.assertIn("rsp#", src)
        self.assertIn("_check_reportable", src)
        self.assertIn("The movie name was", src)
        self.assertIn("normalize_search_query", src)

    def test_script_no_result_mentions_spelling_and_google(self):
        script = load_script()
        self.assertIn("Get Right Spelling", script.SPOLL_NOT_FND)
        self.assertIn("Google Search", script.SPOLL_NOT_FND)


class NormalizeSearchQueryTest(TestCase):
    def setUp(self):
        self.utils = load_utils()

    def test_special_symbols_ignored(self):
        n = self.utils.normalize_search_query
        self.assertEqual(n("O.M: Operation Mole"), "O M Operation Mole")
        self.assertEqual(n("Aakasamlo Oka Tara #Kannada"), "Aakasamlo Oka Tara Kannada")
        self.assertEqual(n("Kgf: Chapter-2 (2026)!!"), "Kgf Chapter 2 2026")
        self.assertEqual(n("Operation_Mole"), "Operation Mole")
        self.assertEqual(n("@war3bot"), "war3bot")
        self.assertEqual(n("  Hello   Kadhal  "), "Hello Kadhal")

    def test_unicode_letters_kept_symbols_only_becomes_empty(self):
        n = self.utils.normalize_search_query
        self.assertEqual(n("മലയാളം സിനിമ"), "മലയാളം സിനിമ")
        self.assertEqual(n("🔥🔥🔥"), "")
        self.assertEqual(n(""), "")
        self.assertEqual(n(None), "")


class ImdbYearReleaseDateTest(TestCase):
    def setUp(self):
        self.utils = load_utils()

    def test_iso_release_and_year(self):
        year, release = self.utils.imdb_year_release_date(
            {"title": "Hello Kadhal", "year": "2024", "release_date": "2024-03-15"}
        )
        self.assertEqual(year, 2024)
        self.assertEqual(release, date(2024, 3, 15))

    def test_long_release_format_and_na_year(self):
        year, release = self.utils.imdb_year_release_date(
            {"title": "Future Film", "year": "N/A", "release_date": "12 Dec 2026"}
        )
        self.assertEqual(year, 2026)
        self.assertEqual(release, date(2026, 12, 12))

    def test_bare_year_release_and_missing_input(self):
        year, release = self.utils.imdb_year_release_date(
            {"title": "Old Film", "year": "1985", "release_date": "1985"}
        )
        self.assertEqual(year, 1985)
        self.assertIsNone(release)
        self.assertEqual(self.utils.imdb_year_release_date(None), (None, None))
        self.assertEqual(self.utils.imdb_year_release_date({}), (None, None))


class ReleaseTitleButtonsTest(TestCase):
    def setUp(self):
        self.utils = load_utils()
        self.utils.temp.U_NAME = "ShobanaFilterBot"

    def test_two_per_row_with_download_links(self):
        rows = self.utils.release_title_buttons(
            ["Ramayana", "Crime 302 (2026)", "Operation Mole"]
        )
        self.assertEqual([len(r) for r in rows], [2, 1])
        self.assertEqual(rows[0][0].text, "Ramayana")
        self.assertEqual(
            rows[0][0].kwargs["url"],
            "https://t.me/ShobanaFilterBot?start=mntgx_Ramayana",
        )
        self.assertEqual(rows[0][0].kwargs["style"], "primary")
        self.assertEqual(rows[1][0].text, "Operation Mole")

    def test_skips_titles_without_usable_link(self):
        self.utils.temp.U_NAME = None
        self.assertEqual(self.utils.release_title_buttons(["Ramayana"]), [])
        self.utils.temp.U_NAME = "ShobanaFilterBot"
        self.assertEqual(self.utils.release_title_buttons([]), [])
        self.assertEqual(self.utils.release_title_buttons(None), [])

    def test_long_ott_title_label_shortened_keeping_year(self):
        rows = self.utils.release_title_buttons(
            ["An Extremely Long Movie Title Goes On Forever (2026)"]
        )
        label = rows[0][0].text
        self.assertLessEqual(len(label), 30)
        self.assertTrue(label.endswith("(2026)"))
        self.assertIn("…", label)


class ShortenButtonLabelTest(TestCase):
    def setUp(self):
        self.utils = load_utils()

    def test_short_text_unchanged_and_whitespace_collapsed(self):
        self.assertEqual(self.utils.shorten_button_label("Kgf  2026"), "Kgf 2026")

    def test_long_text_middle_elided_with_tail_preserved(self):
        raw = "📂[1.4 GB]--A Very Long Movie Name Director Cut 2020 1080p HEVC x265 AAC 5.1"
        label = self.utils.shorten_button_label(raw, limit=48, tail=12)
        self.assertLessEqual(len(label), 48)
        self.assertIn("…", label)
        self.assertTrue(label.endswith(raw[-12:]))
        self.assertTrue(label.startswith("📂[1.4 GB]"))

    def test_end_only_truncation_when_tail_zero(self):
        label = self.utils.shorten_button_label("word " * 20, limit=20, tail=0)
        self.assertLessEqual(len(label), 20)
        self.assertTrue(label.endswith("…"))


class OttListWiringTest(TestCase):
    def test_new_updates_sends_and_pins_ott_list_individual_only(self):
        src = (ROOT / "plugins" / "new_updates.py").read_text()
        self.assertIn("OTT_LIST_MIN_GROUP_MEMBERS = 100", src)
        self.assertIn("async def send_ott_movie_list", src)
        self.assertIn("await send_ott_movie_list(bot)", src)
        self.assertIn("sent.pin()", src)
        self.assertIn("get_chat_members_count", src)
        self.assertIn("get_update_chat_ids", src)
        self.assertIn("release_title_buttons(titles)", src)
        self.assertIn('filters.command("ottlist")', src)
        # Individual mode only: manual command refuses other modes, and the
        # nightly call sits in the individual branch (asserted structurally
        # by the guard text being present with the command handler).
        self.assertIn('CHANNEL_SEND_MODE != "individual"', src)
