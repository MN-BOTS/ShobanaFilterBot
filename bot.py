#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot
import logging
import logging.config
import os
import sys
import asyncio
from datetime import date, datetime
import pytz
import aiohttp

# Get logging configurations
logging.config.fileConfig('logging.conf')
logging.getLogger().setLevel(logging.INFO)
logging.getLogger("pyrogram").setLevel(logging.ERROR)
logging.getLogger("imdbpy").setLevel(logging.ERROR)
logging.getLogger("asyncio").setLevel(logging.CRITICAL - 1)

import tgcrypto
from pyrogram import Client, __version__
from pyrogram.types import BotCommand
from pyrogram.raw.all import layer
from database.ia_filterdb import (
    Media, close_search_worker, drop_unused_indexes, log_storage_summary, mongo_collections,
)
from database.keep_warm import keep_warm
from search_prefetch import refresh as refresh_popular_searches
from database.users_chats_db import db
from info import (SESSION, API_ID, API_HASH, BOT_TOKEN, LOG_STR, LOG_CHANNEL,
                  KEEP_ALIVE_URL, DEFAULT_AUTH_CHANNELS, RANDOM_FSUB,
                  )
from utils import temp
from typing import Union, Optional, AsyncGenerator
from pyrogram import types
from Script import script
from os import environ
from aiohttp import web as webserver

# Peer ID invalid fix
from pyrogram import utils as pyroutils
pyroutils.MIN_CHAT_ID = -999999999999
pyroutils.MIN_CHANNEL_ID = -100999999999999

from plugins.webcode import bot_run
from plugins.new_updates import run_daily_summary

PORT_CODE = environ.get("PORT", "8080")


BOT_COMMANDS = [
    BotCommand("start", "Start the bot"),
    BotCommand("movies", "Latest added movies"),
    BotCommand("series", "Latest added series"),
    BotCommand("connect", "Connect group to PM"),
    BotCommand("disconnect", "Disconnect active chat"),
    BotCommand("connections", "Show your connections"),
    BotCommand("settings", "Open group settings"),
    BotCommand("filter", "Create manual filter"),
    BotCommand("filters", "List filters"),
    BotCommand("gfilter", "Save a global filter (bot admin)"),
    BotCommand("gfilters", "List global filters (bot admin)"),
    BotCommand("delgfilter", "Remove a global filter (bot admin)"),
    BotCommand("imdb", "Search movie/series info"),
    BotCommand("mnsearch", "Search movie/series info"),
    # No /search command on purpose: group search is plain-text — users just
    # type the movie name (CMTsearchbot style) once Group Privacy is OFF.
    BotCommand("deletefiles", "Bulk delete indexed files"),
    BotCommand("dedup", "Preview duplicate catalog cleanup (bot admin)"),
    BotCommand("storage", "MongoDB space report and cleanup (bot admin)"),
    BotCommand("mongo", "Distribute catalog files to channels (bot admin)"),
    BotCommand("stats", "Show database statistics"),
    BotCommand("migrate", "Copy the catalog into new databases (bot admin)"),
    BotCommand("deletext", "Drop the text indexes of a cluster by URL (bot admin)"),
    BotCommand("ottlist", "Send today's OTT list + pin it (bot admin, individual mode)"),
    BotCommand("ping", "Check bot ping")
]
if RANDOM_FSUB:
    BOT_COMMANDS.append(BotCommand("randomfsub", "Manage rotating force-subscribe (bot admin)"))



# ✅ Add this block
async def preload_auth_channels():
    if not await db.get_auth_channels():
        await db.set_auth_channels(DEFAULT_AUTH_CHANNELS)
        logging.info("Set default AUTH_CHANNELs in DB.")

async def _prefetch_search(query):
    """Same arguments as a real first-page search, so the cache key matches."""
    return await Media.get_search_results(query, offset=0, filter=True, fast=True)


async def resume_after_restart(client):
    """Pick up what a restart interrupted: pending channel posts and /mongo."""
    try:
        from plugins import mongo_sender, new_updates
    except Exception:
        logging.exception("Could not import the resume hooks")
        return
    for name, hook in (("settings", new_updates.load_runtime_config),
                       ("pending updates", new_updates.resume_pending_updates),
                       ("/mongo job", mongo_sender.auto_resume)):
        try:
            await hook(client)
        except Exception:
            logging.exception("Could not resume %s", name)


async def keep_alive():
    """Send a request every 111 seconds to keep the bot alive (if required)."""
    async with aiohttp.ClientSession() as session:
        while True:
            try:
                await session.get(KEEP_ALIVE_URL)
                logging.info("Sent keep-alive request.")
            except Exception as e:
                logging.error(f"Keep-alive request failed: {e}")
            await asyncio.sleep(111)


class Bot(Client):

    def __init__(self):
        super().__init__(
            name=SESSION,
            api_id=API_ID,
            api_hash=API_HASH,
            bot_token=BOT_TOKEN,
            workers=50,
            plugins={"root": "plugins"},
            sleep_threshold=5,
        )

    async def kulasthree(self):
        while True:
            await asyncio.sleep(24 * 60 * 60)
            logging.info("🔄 Bot is restarting")
            await self.send_message(chat_id=LOG_CHANNEL, text="🔄 Bot is restarting ...")
            os.execl(sys.executable, sys.executable, *sys.argv)

    async def start(self, **kwargs):
        b_users, b_chats = await db.get_banned()
        temp.BANNED_USERS = b_users
        temp.BANNED_CHATS = b_chats
        await super().start()
        # Free the space the unused indexes hold *before* creating the ones that
        # are needed: on a cluster that is over its quota, index creation is
        # rejected, and the space is often right there.
        try:
            await drop_unused_indexes()
        except Exception:
            logging.exception('Could not drop the unused indexes')
        await asyncio.gather(Media.ensure_indexes(), db.ensure_indexes())
        try:
            await log_storage_summary()
        except Exception:
            logging.exception('Could not log the database sizes')
        if hasattr(Media, 'start_text_index_build'):
            Media.start_text_index_build()
        me = await self.get_me()
        temp.ME = me.id
        temp.U_NAME = me.username
        temp.B_NAME = me.first_name
        self.username = '@' + me.username
        # Group Privacy state drives plain-text group search: when ON (False
        # here) Telegram only sends commands/mentions/replies to a non-admin
        # bot, so plain movie names in groups arrive only in groups where
        # this bot is admin. OFF (True) = CMT-style: every group message is
        # delivered and plain text works without admin.
        temp.CAN_READ_ALL_GROUP_MESSAGES = getattr(me, 'can_read_all_group_messages', None)
        if temp.CAN_READ_ALL_GROUP_MESSAGES:
            logging.info(
                "Group Privacy is OFF: plain-text group search works without "
                "admin (type a movie name). Groups joined under the old "
                "privacy setting must remove + re-add the bot to pick this up."
            )
        elif temp.CAN_READ_ALL_GROUP_MESSAGES is False:
            logging.warning(
                "Group Privacy is ON: in groups where this bot is NOT admin, "
                "Telegram will not deliver plain text, so plain movie-name "
                "search will not trigger there. To enable CMT-style search "
                "without admin: @BotFather /setprivacy -> Disable (or "
                "/mybots -> Bot Settings -> Group Privacy -> Turn off), then "
                "remove + re-add the bot in each group."
            )
        else:
            logging.info("Group Privacy state unavailable from get_me(); assuming unknown.")

        # ✅ preload auth channels from info.py if DB is empty
        await preload_auth_channels()

        logging.info(f"{me.first_name} running on Pyrogram v{__version__} (Layer {layer}) started on {me.username}.")
        logging.info(LOG_STR)
        await self.set_bot_commands(BOT_COMMANDS)
        logging.info("Bot commands synced successfully.")
        await self.send_message(chat_id=LOG_CHANNEL, text=script.RESTART_TXT)

        print("mntg4u</>")

        tz = pytz.timezone('Asia/Kolkata')
        today = date.today()
        now = datetime.now(tz)
        time = now.strftime("%H:%M:%S %p")
        await self.send_message(chat_id=LOG_CHANNEL, text=script.RESTART_GC_TXT.format(today, time))

        asyncio.create_task(self.kulasthree())
        asyncio.create_task(keep_alive())
        asyncio.create_task(keep_warm(mongo_collections))
        asyncio.create_task(refresh_popular_searches(_prefetch_search))
        asyncio.create_task(run_daily_summary(self))
        asyncio.create_task(resume_after_restart(self))

        client = webserver.AppRunner(await bot_run())
        await client.setup()
        bind_address = "0.0.0.0"
        await webserver.TCPSite(client, bind_address, PORT_CODE).start()

    async def stop(self, *args):
        try:
            await super().stop()
        finally:
            await close_search_worker()
        logging.info("Bot stopped. Bye.")

    async def iter_messages(
        self,
        chat_id: Union[int, str],
        limit: int,
        offset: int = 0,
    ) -> Optional[AsyncGenerator["types.Message", None]]:
        current = offset
        while True:
            new_diff = min(200, limit - current)
            if new_diff <= 0:
                return
            messages = await self.get_messages(chat_id, list(range(current, current + new_diff + 1)))
            for message in messages:
                yield message
                current += 1


if __name__ == "__main__":
    Bot().run()
