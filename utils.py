#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot

import html
import logging
import time
import unicodedata
from collections import OrderedDict
from pyrogram.errors import InputUserDeactivated, UserNotParticipant, FloodWait, UserIsBlocked, PeerIdInvalid
from info import LONG_IMDB_DESCRIPTION, MAX_LIST_ELM
import asyncio
from pyrogram.types import Message, InlineKeyboardButton, InlineKeyboardMarkup
from pyrogram import enums
from typing import Union
import re
import os
from datetime import datetime, date as _date
from typing import List, Optional
from database.users_chats_db import db
from bs4 import BeautifulSoup
import requests
from imdb_client import best_match, search_titles, title_details

#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

INDEX_MESSAGE_LINK = re.compile(
    r"(https://)?(t\.me/|telegram\.me/|telegram\.dog/)(c/)?(\d+|[a-zA-Z_0-9]+)/(\d+)$"
)

BTN_URL_REGEX = re.compile(
    r"(\[([^\[]+?)\]\((buttonurl|buttonalert):(?:/{0,2})(.+?)(:same)?\))"
)

HTTP_TIMEOUT = 10

BANNED = {}
SMART_OPEN = '“'
SMART_CLOSE = '”'
START_CHAR = ('\'', '"', SMART_OPEN)

# temp db for banned 
class temp(object):
    BANNED_USERS = []
    BANNED_CHATS = []
    ME = None
    CURRENT=int(os.environ.get("SKIP", 2))
    CANCEL = False
    MELCOW = {}
    U_NAME = None
    B_NAME = None
    SETTINGS = {}
    # BotFather Group Privacy state, filled from get_me() at startup:
    # True = privacy OFF, Telegram delivers every group message (plain-text
    # search works for non-admin bots, like CMTsearchbot). False = privacy ON.
    # None = unknown (not fetched yet, or the fork does not expose it).
    CAN_READ_ALL_GROUP_MESSAGES = None

#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot
from pyrogram.enums import ChatMemberStatus

try:
    from pyrogram.enums import ButtonStyle
except Exception:  # older forks / test stubs without button styles
    ButtonStyle = None

from database.users_chats_db import db
from info import RANDOM_FSUB, REQUEST_FSUB_MODE

JOIN_REQUEST_USERS = {}

_BACKGROUND_TASKS = set()


def run_in_background(coro):
    """Schedule a coroutine without making the caller wait for it.

    Used for log-channel notices and other side effects that must not sit in
    front of a user-visible reply.
    """
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_discard_background_task)


def _discard_background_task(task):
    _BACKGROUND_TASKS.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("Background task failed: %s", exc, exc_info=exc)


_BUTTON_STYLE_VALUES = {
    name: (getattr(ButtonStyle, name, None) if ButtonStyle is not None else None)
    for name in ("PRIMARY", "SUCCESS", "DANGER", "DEFAULT")
}


def styled_button(text, *, url=None, callback_data=None, style=None):
    """Inline button with optional Telegram colour style (blue/green/red).

    Falls back to a plain button on forks without style support.
    """
    kwargs = {}
    if url is not None:
        kwargs["url"] = url
    if callback_data is not None:
        kwargs["callback_data"] = callback_data
    if style:
        style_value = _BUTTON_STYLE_VALUES.get(str(style).upper()) or style
        try:
            return InlineKeyboardButton(text, style=style_value, **kwargs)
        except TypeError:
            pass
    return InlineKeyboardButton(text, **kwargs)


def normalize_search_query(text):
    """Strip special symbols from a search query so punctuation never blocks
    a match: ``O.M: Operation Mole`` and ``O M Operation Mole`` (how the file
    is saved) become the same query, ``#Kannada`` becomes ``Kannada``, and
    ``@user`` becomes ``user``. Unicode letters/digits are kept; every
    symbol/underscore becomes a space and whitespace is collapsed."""
    if not text:
        return ""
    kept = []
    for char in str(text):
        if char == "_":
            kept.append(" ")
            continue
        # Keep letters/numbers/combining marks (Malayalam vowel signs and
        # virama are category M, not \w — a [^\w] regex would split words).
        if unicodedata.category(char)[0] in ("L", "N", "M") or char.isspace():
            kept.append(char)
        else:
            kept.append(" ")
    return re.sub(r"\s+", " ", "".join(kept)).strip()


def imdb_year_release_date(imdb):
    """Pull ``(year, release_date)`` out of a ``get_poster()`` dict.

    ``release_date`` may arrive as ``YYYY-MM-DD``, ``DD Mon YYYY`` /
    ``DD Month YYYY``, a bare year, or ``"N/A"`` — all handled. Returns
    ``(None, None)`` for missing/non-dict input.
    """
    if not isinstance(imdb, dict):
        return None, None
    release = None
    raw_release = str(imdb.get("release_date") or "").strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw_release)
    if match:
        try:
            release = _date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            release = None
    if release is None:
        for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d"):
            try:
                release = datetime.strptime(raw_release, fmt).date()
                break
            except (TypeError, ValueError):
                continue
    year = None
    year_match = re.search(r"\b(19\d{2}|20\d{2})\b", str(imdb.get("year") or ""))
    if year_match:
        year = int(year_match.group(1))
    if year is None and release is not None:
        year = release.year
    if year is None:
        year_match = re.search(r"\b(19\d{2}|20\d{2})\b", raw_release)
        if year_match:
            year = int(year_match.group(1))
    return year, release


def strip_bot_mention(text, bot_name=None):
    """Remove a leading ``@BotUsername`` mention from a group search query.

    The primary CMT-style mode needs no mention at all: with BotFather Group
    Privacy OFF Telegram delivers plain group text (``Kgf``) to a non-admin
    bot. This only cleans up the fallback case where a user still writes
    ``@ShobanaFilterBot Kgf`` — searching for the literal mention would
    otherwise find nothing.
    """
    if not text:
        return text
    cleaned = str(text).strip()
    name = (bot_name if bot_name is not None else temp.U_NAME or '').lstrip('@').lower()
    while cleaned.startswith('@'):
        parts = cleaned.split(None, 1)
        token = parts[0][1:].lower()
        if name and token != name:
            break
        cleaned = parts[1].strip() if len(parts) > 1 else ''
    return cleaned


def group_plain_text_status(can_read_all=None, is_admin=None):
    """Can Telegram deliver plain group text to this bot in a group?

    Returns ``"ready"`` when plain-text search (just type the movie name,
    no command/mention/admin) will work, ``"privacy_on"`` when it will NOT
    arrive (privacy ON and bot not admin), and ``"unknown"`` when neither
    fact is known yet.
    """
    if can_read_all is True:
        return "ready"
    if is_admin is True:
        return "ready"
    if can_read_all is False and is_admin is False:
        return "privacy_on"
    return "unknown"


def group_setup_notice(can_read_all=None, is_admin=None):
    """HTML notice appended to the group ``/start`` reply.

    Tells the group (and especially its admins/owner) whether plain-text
    movie search works here as-is, or what the bot owner must change in
    BotFather to get CMT-style behaviour without making the bot admin.
    """
    status = group_plain_text_status(can_read_all, is_admin)
    if status == "ready":
        return (
            "<blockquote>✅ <b>Group search ready — no admin needed.</b>\n"
            "Just type a movie or series name (e.g. <code>Aot</code>, "
            "<code>Kgf 2026</code>) and results will appear here.\n"
            "No command or @mention needed.</blockquote>"
        )
    if status == "privacy_on":
        return (
            "<blockquote>⚠️ <b>Plain-text search is not active in this group yet.</b>\n"
            "Telegram is not sending normal messages (like <code>Kgf</code>) to me "
            "because my BotFather <b>Group Privacy</b> is ON and I am not an admin here.\n"
            "<b>Bot owner fix:</b> @BotFather → <code>/setprivacy</code> → "
            "<b>Disable</b> (or /mybots → Bot Settings → Group Privacy → Turn off), "
            "then <b>remove me from this group and add me again</b> — existing groups "
            "keep the old setting until I rejoin.\n"
            "After that, users just type the movie name — no command and no admin needed. "
            "(Making me admin here also works.)</blockquote>"
        )
    return (
        "<blockquote>💡 <b>Group search:</b> just type a movie or series name "
        "(e.g. <code>Aot</code>, <code>Kgf 2026</code>) and results will appear here — "
        "no command needed. If I don't reply, the bot owner should turn OFF "
        "Group Privacy in @BotFather and re-add me to the group.</blockquote>"
    )


def download_now_url(title, bot_name=None):
    """Bot search deep link for a title — the same ``mntgx_`` link the
    ``⬇️ Download`` button on new-update cards uses
    (``https://t.me/<bot>?start=mntgx_<title>``; ``/start`` turns it back
    into a catalog search in PM). Returns ``None`` without a bot username
    or a usable title key."""
    name = (bot_name if bot_name is not None else temp.U_NAME or "").lstrip("@")
    key = re.sub(r"[^a-zA-Z0-9_]+", "_", str(title or "")).strip("_")[:50]
    if not name or not key:
        return None
    return f"https://t.me/{name}?start=mntgx_{key}"


def shorten_button_label(text, limit=42, tail=12):
    """Shorten a long inline-button label in the middle: keep the head,
    an ellipsis, and the tail (where quality/language/year usually sit in
    raw filenames). Telegram buttons cannot scroll/marquee natively —
    animating them would need constant message edits (slow, flood-prone) —
    so a readable shortened label is the zero-cost alternative."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(cleaned) <= limit:
        return cleaned
    tail = max(0, min(int(tail or 0), limit - 1))
    head_len = limit - tail - 1  # 1 char for the ellipsis
    head = cleaned[:head_len].rstrip()
    # Prefer a word boundary in the head when one is reasonably close.
    if " " in head and len(head) > head_len * 0.6:
        head = head.rsplit(" ", 1)[0]
    if tail:
        return f"{head}…{cleaned[-tail:].lstrip()}"
    return f"{head}…"


def today_release_title(entry):
    """Clean display title from one ``db.get_daily_added()`` entry.

    Handles every stored format (see plugins/new_updates.py):
    ``🎬 <b>Title (2026)</b> — Malayalam | 1080P``, ``##SERIES##...##TITLE##X``,
    a plain display name, and raw filenames (``Title.2026.1080p...``).
    OTT-list entries carry a ``YYYY-MM-DD|`` announcement-date prefix
    (see ``db.add_ott_added`` usage in new_updates) which is stripped here.
    Returns ``None`` for empty/unparseable entries.
    """
    if entry is None:
        return None
    text = str(entry).strip()
    if not text:
        return None
    text = re.sub(r"^\d{4}-\d{2}-\d{2}\|", "", text)
    if text.startswith("##SERIES##"):
        marker = "##TITLE##"
        if marker not in text:
            return None
        text = text.rsplit(marker, 1)[1].strip()
    text = re.sub(r"^[🎬📺]\s*", "", text)
    # Formatted daily lines carry extras after an em dash: "Title — Lang | HQ".
    text = text.split(" — ")[0].strip()
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = re.sub(r"\s+", " ", text).strip(" -._•")
    if any(sep in text for sep in "._") or re.search(
        r"\b(1080p|720p|480p|x264|x265|webrip|hdrip)\b", text, re.I
    ):
        clean = re.sub(r"[._\-]+", " ", text)
        year = re.search(r"\b(19\d{2}|20\d{2})\b", clean)
        title = clean.split(year.group(1))[0].strip() if year else clean
        title = re.sub(
            r"\b(1080p|720p|480p|x264|x265|webrip|hdrip|web-dl|blu ?ray|aac|esub|mkv|mp4)\b",
            "",
            title,
            flags=re.I,
        )
        text = re.sub(r"\s+", " ", title).strip(" -._")
        if year and text and year.group(1) not in text:
            text = f"{text} ({year.group(1)})"
    return text or None


def today_release_titles(entries, limit=8):
    """Deduped (case-insensitive) clean titles from today's added entries."""
    seen = set()
    titles = []
    for entry in entries or []:
        title = today_release_title(entry)
        if not title:
            continue
        key = title.lower()
        if key in seen:
            continue
        seen.add(key)
        titles.append(title)
        if len(titles) >= limit:
            break
    return titles


def release_title_buttons(titles, per_row=2, style="primary"):
    """URL button rows for a list of release titles (2 per row, like the
    reference OTT-list screenshot). Every button uses the same
    ``mntgx_`` DownloadNow deep link as new-update cards; titles without a
    usable link are skipped."""
    rows = []
    row = []
    for title in titles or []:
        url = download_now_url(title)
        if not url:
            continue
        # Clean OTT titles: cap the label (keeping the trailing year) so
        # big titles stay readable instead of being cut mid-word by clients.
        label = shorten_button_label(title, limit=30, tail=8)
        row.append(styled_button(label, url=url, style=style))
        if len(row) >= max(1, per_row):
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


def claim_no_result_report(store, token, clicker_id):
    """Check a no-result “Report to Admin” click against its token store.

    Returns ``(status, record)`` where status is ``"not_found"`` (expired /
    unknown token), ``"not_requester"`` (someone other than the person who
    sent the movie query), ``"already_reported"`` (the one allowed report
    was already used) or ``"ok"`` (this click may report — caller must then
    call :func:`mark_no_result_reported` once admins are notified).
    """
    record = store.get(token) if store else None
    if record is None:
        return "not_found", None
    if clicker_id != record.get("requester_id"):
        return "not_requester", record
    if record.get("reported"):
        return "already_reported", record
    return "ok", record


def mark_no_result_reported(store, token):
    """Burn a report token so the button is one-time-only. Returns record."""
    record = store.get(token) if store else None
    if record is not None:
        record["reported"] = True
    return record


async def get_fixed_fsub_channels():
    if RANDOM_FSUB:
        from random_fsub import rotation

        fixed = await rotation.fixed()
        if fixed is not None:
            return [fixed]
    return await db.get_auth_channels()


async def is_subscribed(user_id: int, client, *, channels=None) -> bool:
    auth_channels = await get_fixed_fsub_channels() if channels is None else channels
    if not auth_channels:
        return True  # No channels to check

    requested_channels = set()
    if REQUEST_FSUB_MODE:
        requested_channels = set(JOIN_REQUEST_USERS.get(user_id, set()))
        try:
            requested_channels.update(await db.get_join_user_channels(user_id))
        except Exception as e:
            logger.warning("Unable to load join request users from database: %s", e)

    for channel in auth_channels:
        is_member = False
        try:
            member = await client.get_chat_member(channel, user_id)
            if member.status in [
                ChatMemberStatus.MEMBER,
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.OWNER,
            ]:
                is_member = True
        except Exception:
            pass

        if is_member:
            continue  # Channel satisfied via membership/admin

        # If REQUEST_FSUB_MODE is enabled, also accept a pending join request
        if REQUEST_FSUB_MODE and channel in requested_channels:
            continue  # Channel satisfied via join request

        # Channel not satisfied by either condition
        return False

    return True

async def get_or_create_invite_link(client, channel: int, purpose: str, **kwargs) -> Optional[str]:
    cached_link = await db.get_invite_link(channel, purpose)
    if cached_link:
        return cached_link

    try:
        invite = await client.create_chat_invite_link(
            channel,
            name=kwargs.pop("name", "BotAccess"),
            **kwargs,
        )
    except Exception as e:
        logger.warning("Unable to create invite link for %s: %s", channel, e)
        return None

    await db.save_invite_link(channel, purpose, invite.invite_link)
    return invite.invite_link


async def get_chat_join_link(
    client,
    channel: int,
    purpose: str = "fsub",
    creates_join_request: Optional[bool] = None,
) -> Optional[str]:
    try:
        chat = await client.get_chat(int(channel))
        if chat.username:
            return f"https://t.me/{chat.username}"
    except Exception:
        pass

    join_request_mode = REQUEST_FSUB_MODE if creates_join_request is None else creates_join_request
    purpose_key = f"{purpose}:request" if join_request_mode else f"{purpose}:direct"
    return await get_or_create_invite_link(
        client,
        int(channel),
        purpose_key,
        creates_join_request=join_request_mode,
        name="BotAuthAccess",
    )


async def create_invite_links(client, *, channels=None) -> dict:
    links = {}
    auth_channels = await get_fixed_fsub_channels() if channels is None else channels
    for channel in auth_channels:
        link = await get_chat_join_link(client, int(channel), purpose="fsub")
        if link:
            links[channel] = link
    return links


OTT_UPDATE_CHANNEL_LABEL = "📺 OTT Updates Channel"
OTT_UPDATE_CHANNEL_URL = "https://t.me/+_WQ5ZtFGvJpjYzE1"
MOVIE_GROUP_2_LABEL = "👥 Movie Group 2"
MOVIE_GROUP_1_LABEL = "🎬 Movie Group 1"
MOVIE_GROUP_1_URL = "https://t.me/+lDqwbJoxdv03ZDk0"


async def get_fixed_request_group_link(client):
    """Join-request invite link for the fixed random-FSUB group, if set."""
    try:
        fixed_channels = await get_fixed_fsub_channels()
        if not fixed_channels:
            return None
        return await get_or_create_invite_link(
            client,
            int(fixed_channels[0]),
            "random_fsub:request",
            creates_join_request=True,
            name="Movie Group 2",
        )
    except Exception:
        logger.exception("Failed to get fixed random FSUB request group link")
        return None


def file_group_links_blockquote(group2_link=None) -> str:
    lines = [f'<a href="{OTT_UPDATE_CHANNEL_URL}">📺 OTT Updates Channel</a>']
    if group2_link:
        lines.append(f'<a href="{group2_link}">👥 Movie Group 2</a>')
    lines.append(f'<a href="{MOVIE_GROUP_1_URL}">🎬 Movie Group 1</a>')
    return "<blockquote><b>🍿 Join with us</b>\n" + "\n".join(lines) + "</blockquote>"


def append_file_group_links(caption, group2_link=None) -> str:
    caption = caption or ""
    if (
        OTT_UPDATE_CHANNEL_URL in caption
        and MOVIE_GROUP_1_URL in caption
        and (not group2_link or group2_link in caption)
    ):
        return caption
    suffix = file_group_links_blockquote(group2_link)
    joined = f"{caption}\n\n{suffix}" if caption else suffix
    if len(joined) <= 1024:  # Telegram media caption limit
        return joined
    limit = max(1024 - len(suffix) - 2, 0)
    base = caption[:limit].rsplit("\n", 1)[0] if "\n" in caption[:limit] else caption[:limit]
    base = re.sub(r"\s*<[^>]*$", "", base)
    while base.count("<blockquote") > base.count("</blockquote>"):
        idx = base.rfind("<blockquote")
        if idx == -1:
            break
        base = base[:idx].rstrip()
    return f"{base}\n\n{suffix}" if base else suffix


def file_link_buttons(group2_link=None) -> InlineKeyboardMarkup:
    """Colourful OTT / movie-group button rows for file-delivery messages."""
    rows = [[styled_button(OTT_UPDATE_CHANNEL_LABEL, url=OTT_UPDATE_CHANNEL_URL, style="primary")]]
    group_row = []
    if group2_link:
        group_row.append(styled_button(MOVIE_GROUP_2_LABEL, url=group2_link, style="success"))
    group_row.append(styled_button(MOVIE_GROUP_1_LABEL, url=MOVIE_GROUP_1_URL, style="primary"))
    rows.append(group_row)
    return InlineKeyboardMarkup(rows)

#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot


def search_imdb(query, page=1):
    """Search IMDb through the ayyodb package (see ``imdb_client``)."""
    return search_titles(query, page=page)


async def search_imdb_async(query, page=1):
    return await asyncio.to_thread(search_imdb, query, page)


# IMDb lookups are repeated for the same popular titles and are stable, while
# each uncached lookup costs an IMDb search plus a details request. Cache
# successful results briefly; failures are never cached so an IMDb outage does
# not stick.
_POSTER_CACHE = OrderedDict()
_POSTER_CACHE_TTL = 600.0
_POSTER_CACHE_MAX = 512


def _poster_cache_key(query, bulk, id, file, kind):
    return (
        str(query or '').strip().lower(),
        bool(bulk),
        bool(id),
        str(file).lower() if file else None,
        kind,
    )


def _copy_poster_result(result):
    if isinstance(result, list):
        return [dict(item) if isinstance(item, dict) else item for item in result]
    if isinstance(result, dict):
        return dict(result)
    return result


def _get_cached_poster(key):
    entry = _POSTER_CACHE.get(key)
    if entry is None:
        return None
    expires_at, result = entry
    if expires_at < time.monotonic():
        _POSTER_CACHE.pop(key, None)
        return None
    _POSTER_CACHE.move_to_end(key)
    return _copy_poster_result(result)


def _store_poster(key, result):
    if not result:
        return
    _POSTER_CACHE[key] = (time.monotonic() + _POSTER_CACHE_TTL, _copy_poster_result(result))
    _POSTER_CACHE.move_to_end(key)
    while len(_POSTER_CACHE) > _POSTER_CACHE_MAX:
        _POSTER_CACHE.popitem(last=False)


async def get_poster(query, bulk=False, id=False, file=None, kind=None):
    cache_key = _poster_cache_key(query, bulk, id, file, kind)
    cached = _get_cached_poster(cache_key)
    if cached is not None:
        return cached
    result = await _fetch_poster(query, bulk=bulk, id=id, file=file, kind=kind)
    _store_poster(cache_key, result)
    return _copy_poster_result(result) if result else result


async def _fetch_poster(query, bulk=False, id=False, file=None, kind=None):
    if not id:
        # https://t.me/GetTGLink/4183
        query = (query.strip()).lower()
        title = query
        year = re.findall(r'[1-2]\d{3}$', query, re.IGNORECASE)
        if year:
            year = list_to_str(year[:1])
            title = (query.replace(year, "")).strip()
        elif file is not None:
            year = re.findall(r'[1-2]\d{3}', file, re.IGNORECASE)
            if year:
                year = list_to_str(year[:1]) 
        else:
            year = None
        try:
            search_data = await search_imdb_async(title, page=1)
        except Exception as e:
            logger.warning("IMDb search unavailable for %r: %s", title, e)
            return None
        movie_list = search_data.get("results") or []
        if not movie_list:
            return None
        if year:
            filtered = [m for m in movie_list if str(m.get("Year")) == str(year)]
            if not filtered:
                filtered = movie_list
        else:
            filtered = movie_list
        movie_list = [m for m in filtered if m.get("Type") in ["movie", "series", "tvseries"]] or filtered
        if bulk:
            return movie_list
        # Search results are ranked by the source's own relevance signal; pick the
        # title that actually matches the request instead of trusting result #1.
        movieid = (best_match(movie_list, title, year) or movie_list[0]).get("imdbID")
    else:
        movieid = query

    try:
        movie = await asyncio.to_thread(title_details, movieid)
    except Exception as e:
        # Never let an IMDb outage break the search reply or the caption queue.
        logger.warning("IMDb details unavailable for %s: %s", movieid, e)
        return None

    plot = movie.get("Plot") or ""
    if plot and len(plot) > 800:
        plot = plot[:800] + "..."

    # ayyo-db's title detail has no Type, so fall back to the kind carried by the
    # search button in the callback data (old buttons have none at all).
    title_type = movie.get("Type")
    kind_value = title_type if title_type not in (None, "N/A") else (kind or "movie")

    return {
        'title': movie.get('Title'),
        'votes': "N/A",
        "aka": "N/A",
        "seasons": "N/A",
        "box_office": "N/A",
        'localized_title': movie.get('Title'),
        'kind': kind_value,
        "imdb_id": movie.get('imdbID'),
        "cast": movie.get("Stars", "N/A"),
        "runtime": movie.get("Runtime", "N/A"),
        "countries": "N/A",
        "certificates": "N/A",
        "languages": movie.get("Language", "N/A"),
        "director": movie.get("Director", "N/A"),
        "writer": movie.get("Writer", "N/A"),
        "producer": "N/A",
        "composer": "N/A",
        "cinematographer": "N/A",
        "music_team": "N/A",
        "distributors": "N/A",
        'release_date': movie.get("ReleaseDate") or movie.get("Year") or "N/A",
        'year': movie.get('Year'),
        'genres': movie.get("Genres", "N/A"),
        'poster': movie.get('Poster'),
        'plot': plot,
        'rating': str(movie.get("imdbRating", "N/A")),
        'url': f"https://www.imdb.com/title/{movieid}"
    }
# https://github.com/odysseusmax/animated-lamp/blob/2ef4730eb2b5f0596ed6d03e7b05243d93e3415b/bot/utils/broadcast.py#L37

async def broadcast_messages(user_id, message):
    try:
        await message.copy(chat_id=user_id)
        return True, "Success"
    except FloodWait as e:
        wait_for = getattr(e, "value", None) or getattr(e, "x", 0)
        await asyncio.sleep(int(wait_for) + 1)
        return await broadcast_messages(user_id, message)
    except InputUserDeactivated:
        await db.delete_user(int(user_id))
        logging.info(f"{user_id}-Removed from Database, since deleted account.")
        return False, "Deleted"
    except UserIsBlocked:
        logging.info(f"{user_id} -Blocked the bot.")
        return False, "Blocked"
    except PeerIdInvalid:
        await db.delete_user(int(user_id))
        logging.info(f"{user_id} - PeerIdInvalid")
        return False, "Deleted"
    except Exception as e:
        return False, "Error"

async def search_gagala(text):
    usr_agent = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/61.0.3163.100 Safari/537.36'
        }
    text = text.replace(" ", '+')
    url = f'https://www.google.com/search?q={text}'
    response = await asyncio.to_thread(requests.get, url, headers=usr_agent, timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'html.parser')
    titles = soup.find_all( 'h3' )
    return [title.getText() for title in titles]


async def get_settings(group_id):
    settings = temp.SETTINGS.get(group_id)
    if not settings:
        settings = await db.get_settings(group_id)
        temp.SETTINGS[group_id] = settings
    return settings
    
async def save_group_settings(group_id, key, value):
    current = await get_settings(group_id)
    current[key] = value
    temp.SETTINGS[group_id] = current
    await db.update_settings(group_id, current)
    
def get_size(size):
    """Get size in readable format"""

    units = ["Bytes", "KB", "MB", "GB", "TB", "PB", "EB"]
    size = float(size)
    i = 0
    while size >= 1024.0 and i < len(units):
        i += 1
        size /= 1024.0
    return "%.2f %s" % (size, units[i])

def split_list(l, n):
    for i in range(0, len(l), n):
        yield l[i:i + n]  

def get_file_id(msg: Message):
    if msg.media:
        for message_type in (
            "photo",
            "animation",
            "audio",
            "document",
            "video",
            "video_note",
            "voice",
            "sticker"
        ):
            obj = getattr(msg, message_type)
            if obj:
                setattr(obj, "message_type", message_type)
                return obj

def extract_user(message: Message) -> Union[int, str]:
    """extracts the user from a message"""
    # https://github.com/SpEcHiDe/PyroGramBot/blob/f30e2cca12002121bad1982f68cd0ff9814ce027/pyrobot/helper_functions/extract_user.py#L7
    user_id = None
    user_first_name = None
    if message.reply_to_message:
        user_id = message.reply_to_message.from_user.id
        user_first_name = message.reply_to_message.from_user.first_name

    elif len(message.command) > 1:
        if (
            len(message.entities) > 1 and
            message.entities[1].type == enums.MessageEntityType.TEXT_MENTION
        ):
           
            required_entity = message.entities[1]
            user_id = required_entity.user.id
            user_first_name = required_entity.user.first_name
        else:
            user_id = message.command[1]
            # don't want to make a request -_-
            user_first_name = user_id
        try:
            user_id = int(user_id)
        except ValueError:
            pass
    else:
        user_id = message.from_user.id
        user_first_name = message.from_user.first_name
    return (user_id, user_first_name)

def list_to_str(k):
    if not k:
        return "N/A"
    elif len(k) == 1:
        return str(k[0])
    elif MAX_LIST_ELM:
        k = k[:int(MAX_LIST_ELM)]
        return ' '.join(f'{elem}, ' for elem in k)
    else:
        return ' '.join(f'{elem}, ' for elem in k)

def last_online(from_user):
    time = ""
    if from_user.is_bot:
        time += "🤖 Bot :("
    elif from_user.status == enums.UserStatus.RECENTLY:
        time += "Recently"
    elif from_user.status == enums.UserStatus.LAST_WEEK:
        time += "Within the last week"
    elif from_user.status == enums.UserStatus.LAST_MONTH:
        time += "Within the last month"
    elif from_user.status == enums.UserStatus.LONG_AGO:
        time += "A long time ago :("
    elif from_user.status == enums.UserStatus.ONLINE:
        time += "Currently Online"
    elif from_user.status == enums.UserStatus.OFFLINE:
        time += from_user.last_online_date.strftime("%a, %d %b %Y, %H:%M:%S")
    return time


def split_quotes(text: str) -> List:
    if not any(text.startswith(char) for char in START_CHAR):
        return text.split(None, 1)
    counter = 1  # ignore first char -> is some kind of quote
    while counter < len(text):
        if text[counter] == "\\":
            counter += 1
        elif text[counter] == text[0] or (text[0] == SMART_OPEN and text[counter] == SMART_CLOSE):
            break
        counter += 1
    else:
        return text.split(None, 1)

    # 1 to avoid starting quote, and counter is exclusive so avoids ending
    key = remove_escapes(text[1:counter].strip())
    # index will be in range, or `else` would have been executed and returned
    rest = text[counter + 1:].strip()
    if not key:
        key = text[0] + text[0]
    return list(filter(None, [key, rest]))

def parser(text, keyword, *, alert_prefix="alertmessage"):
    if "buttonalert" in text:
        text = (text.replace("\n", "\\n").replace("\t", "\\t"))
    buttons = []
    note_data = ""
    prev = 0
    i = 0
    alerts = []
    for match in BTN_URL_REGEX.finditer(text):
        # Check if btnurl is escaped
        n_escapes = 0
        to_check = match.start(1) - 1
        while to_check > 0 and text[to_check] == "\\":
            n_escapes += 1
            to_check -= 1

        # if even, not escaped -> create button
        if n_escapes % 2 == 0:
            note_data += text[prev:match.start(1)]
            prev = match.end(1)
            if match.group(3) == "buttonalert":
                # create a thruple with button label, url, and newline status
                if bool(match.group(5)) and buttons:
                    buttons[-1].append(InlineKeyboardButton(
                        text=match.group(2),
                        callback_data=f"{alert_prefix}:{i}:{keyword}"
                    ))
                else:
                    buttons.append([InlineKeyboardButton(
                        text=match.group(2),
                        callback_data=f"{alert_prefix}:{i}:{keyword}"
                    )])
                i += 1
                alerts.append(match.group(4))
            elif bool(match.group(5)) and buttons:
                buttons[-1].append(InlineKeyboardButton(
                    text=match.group(2),
                    url=match.group(4).replace(" ", "")
                ))
            else:
                buttons.append([InlineKeyboardButton(
                    text=match.group(2),
                    url=match.group(4).replace(" ", "")
                )])

        else:
            note_data += text[prev:to_check]
            prev = match.start(1) - 1
    else:
        note_data += text[prev:]

    try:
        return note_data, buttons, alerts
    except:
        return note_data, buttons, None

def remove_escapes(text: str) -> str:
    res = ""
    is_escaped = False
    for counter in range(len(text)):
        if is_escaped:
            res += text[counter]
            is_escaped = False
        elif text[counter] == "\\":
            is_escaped = True
        else:
            res += text[counter]
    return res


def humanbytes(size):
    if not size:
        return ""
    power = 2**10
    n = 0
    Dic_powerN = {0: ' ', 1: 'Ki', 2: 'Mi', 3: 'Gi', 4: 'Ti'}
    while size > power:
        size /= power
        n += 1
    return str(round(size, 2)) + " " + Dic_powerN[n] + 'B'
