# Kanged From @TroJanZheX
#hyper link mode by mn-bots
import asyncio
import re
import ast
import math
from urllib.parse import quote_plus
from pyrogram.errors.exceptions.bad_request_400 import MediaEmpty, PhotoInvalidDimensions, WebpageMediaEmpty
from Script import script
import pyrogram
from database.connections_mdb import active_connection, all_connections, delete_connection, if_active, make_active, \
    make_inactive
from info import (
    ADMINS, AUTH_USERS, CUSTOM_FILE_CAPTION, AUTH_GROUPS, P_TTI_SHOW_OFF, IMDB,
    SINGLE_BUTTON, SPELL_CHECK_REPLY, IMDB_TEMPLATE, DATABASE_URI, DATABASE_URI2, DATABASE_URI3, DATABASE_URI4, DATABASE_URI5,
    POSTGRES_STORAGE_LIMIT_BYTES, DELETE_USER_SEARCH_MESSAGE, PM_SEARCH_ENABLED,
    PM_SEARCH_GROUP_LINK, PM_SEARCH_REDIRECT_TEXT, PROTECT_CONTENT, RANDOM_FSUB,
)
from pyrogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from pyrogram import Client, filters, enums
from pyrogram.errors import FloodWait, UserIsBlocked, MessageNotModified, PeerIdInvalid
from utils import INDEX_MESSAGE_LINK, get_size, is_subscribed, get_poster, search_gagala, temp, get_settings, save_group_settings, create_invite_links
from database.users_chats_db import db
from info import HYPER_MODE
from database.ia_filterdb import Media, get_file_details, get_search_results
from database.global_filters import get_global_filters
from database.filters_mdb import (
    del_all,
    find_filter,
    get_filters,
)
import logging
import search_profile

logger = logging.getLogger(__name__)
logger.setLevel(logging.ERROR)

# Search profiling is owner/admin-only, so normal users never pay for it.
search_profile.configure(admin for admin in ADMINS if isinstance(admin, int))

BUTTONS = {}
_RESULT_TOKENS = {}
_BACKGROUND_TASKS = set()
MONGO_DB_CAP_BYTES = 536870912
MONGO_DB_COUNT = len([u for u in (DATABASE_URI, DATABASE_URI2, DATABASE_URI3, DATABASE_URI4, DATABASE_URI5) if u])
SPELL_CHECK = {}
_PM_SEARCH_SETTINGS = {
    'button': SINGLE_BUTTON,
    'file_secure': PROTECT_CONTENT,
    'imdb': IMDB,
    'spell_check': SPELL_CHECK_REPLY,
    'template': IMDB_TEMPLATE,
}


async def _search_settings(chat):
    # Private chats use global defaults, not a database/group cache entry for
    # every user who searches.
    if chat.type == enums.ChatType.PRIVATE:
        return _PM_SEARCH_SETTINGS
    return await get_settings(chat.id)


def _can_search_in_pm(user):
    return user is not None and user.id not in temp.BANNED_USERS and (
        not AUTH_USERS or user.id in AUTH_USERS
    )


async def _search_message_filter(_, __, message):
    if not message.text or message.text.startswith('/'):
        return False
    if message.chat.type != enums.ChatType.PRIVATE:
        return True
    # Leave indexing submissions and banned-user notices to their own handlers.
    return (
        message.from_user is not None
        and message.from_user.id not in temp.BANNED_USERS
        and not message.forward_origin
        and not INDEX_MESSAGE_LINK.search(message.text)
    )


def _file_results(files, settings, *, separator):
    """Build both result formats with the same /start link and protection flag."""
    prefix = 'filep' if settings['file_secure'] else 'file'
    buttons = []
    lines = []
    for file in files:
        link = f"https://t.me/{temp.U_NAME}?start={prefix}_{file.file_id}"
        size = get_size(file.file_size)
        if HYPER_MODE:
            lines.append(f"📁 {size} - [{file.file_name}]({link})")
        elif settings['button']:
            buttons.append([InlineKeyboardButton(f"📂[{size}]{separator}{file.file_name}", url=link)])
        else:
            buttons.append([
                InlineKeyboardButton(file.file_name, url=link),
                InlineKeyboardButton(size, url=link),
            ])
    return "\n".join(lines), buttons


async def _delete_user_search_message(message):
    if not DELETE_USER_SEARCH_MESSAGE:
        return
    try:
        await message.delete()
    except Exception:
        logger.exception("Failed to delete user search message")


async def _send_pm_search_redirect(message):
    text = PM_SEARCH_REDIRECT_TEXT.format(group_link=PM_SEARCH_GROUP_LINK)
    buttons = InlineKeyboardMarkup([[
        InlineKeyboardButton("👇 Join / Open Group", url=PM_SEARCH_GROUP_LINK)
    ]])
    await message.reply_text(
        text=text,
        reply_markup=buttons,
        disable_web_page_preview=True,
    )


async def search_in_pm(client, message):
    if not PM_SEARCH_ENABLED:
        return await _send_pm_search_redirect(message)
    if not _can_search_in_pm(message.from_user):
        return
    if not RANDOM_FSUB and not await is_subscribed(message.from_user.id, client):
        links = await create_invite_links(client)
        buttons = [[InlineKeyboardButton("Join required channel", url=url)] for url in links.values()]
        return await message.reply_text(
            "Join the required channels, then send the title again.",
            reply_markup=InlineKeyboardMarkup(buttons) if buttons else None,
        )
    await apply_global_filter(client, message, require_fixed=RANDOM_FSUB)
    await auto_filter(client, message)


@Client.on_message((filters.group | filters.private) & filters.text & filters.incoming
                   & filters.create(_search_message_filter))
async def give_filter(client, message):
    if message.chat.type == enums.ChatType.PRIVATE:
        await search_in_pm(client, message)
        if DELETE_USER_SEARCH_MESSAGE and (message.chat.id, message.id) in SPELL_CHECK:
            _run_in_background(_delete_later(message, 180))
        else:
            await _delete_user_search_message(message)
        return

    await manual_filters(client, message)
    await apply_global_filter(client, message)
    await auto_filter(client, message)
    # A spelling suggestion needs the original message as its reply target.
    if DELETE_USER_SEARCH_MESSAGE and (message.chat.id, message.id) in SPELL_CHECK:
        _run_in_background(_delete_later(message, 180))
    else:
        await _delete_user_search_message(message)

@Client.on_callback_query(filters.regex(r"^next"))
async def next_page(bot, query):
    if query.message.chat.type == enums.ChatType.PRIVATE and (
        not PM_SEARCH_ENABLED or not _can_search_in_pm(query.from_user)
    ):
        return await query.answer("Private search is unavailable.", show_alert=True)
    ident, req, key, offset = query.data.split("_")
    if int(req) not in [query.from_user.id, 0]:
        return await query.answer("**Search for Yourself**🔎", show_alert=True)

    try:
        offset = int(offset)
    except:
        offset = 0

    search = BUTTONS.get(key)
    if not search:
        await query.answer(script.OLD_MES, show_alert=True)
        return

    search_stats = {} if search_profile.is_admin(query.from_user) else None
    search_started = search_profile.start()
    files, n_offset, total, search_time = await get_search_results(
        search, offset=offset, filter=True, fast=True, return_time=True, stats=search_stats
    )
    search_profile.log(query.from_user, search, search_stats, search_started, len(files))
    try:
        n_offset = int(n_offset)
    except:
        n_offset = 0

    if not files:
        return

    settings = await _search_settings(query.message.chat)

    cap_text, btn = _file_results(files, settings, separator=" ➵ ")

    if 0 < offset <= 10:
        off_set = 0
    elif offset == 0:
        off_set = None
    else:
        off_set = offset - 10

    if n_offset == 0:
        btn.append(
            [
                InlineKeyboardButton("◀️ BACK", callback_data=f"next_{req}_{key}_{off_set}"),
                InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages")
            ]
        )
    elif off_set is None:
        btn.append(
            [
                InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages"),
                InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{req}_{key}_{n_offset}")
            ]
        )
    else:
        btn.append(
            [
                InlineKeyboardButton("◀️ BACK", callback_data=f"next_{req}_{key}_{off_set}"),
                InlineKeyboardButton(f"📃 {math.ceil(int(offset) / 10) + 1} / {math.ceil(total / 10)}", callback_data="pages"),
                InlineKeyboardButton("NEXT ▶️", callback_data=f"next_{req}_{key}_{n_offset}")
            ]
        )

    try:
        if HYPER_MODE:
            await query.edit_message_text(
                text=cap_text,
                reply_markup=InlineKeyboardMarkup(btn),
                parse_mode=enums.ParseMode.MARKDOWN,
                disable_web_page_preview=True
            )
        else:
            await query.edit_message_reply_markup(
                reply_markup=InlineKeyboardMarkup(btn)
            )
    except MessageNotModified:
        pass

    await query.answer()

@Client.on_callback_query(filters.regex(r"^spol")) 
async def advantage_spoll_choker(bot, query):
    if query.message.chat.type == enums.ChatType.PRIVATE and (
        not PM_SEARCH_ENABLED or not _can_search_in_pm(query.from_user)
    ):
        return await query.answer("Private search is unavailable.", show_alert=True)
    _, user, movie_ = query.data.split('#')
    if int(user) != 0 and query.from_user.id != int(user):
        return await query.answer("Search for Yourself🔎", show_alert=True)
    if movie_ == "close_spellcheck":
        return await query.message.delete()
    original = query.message.reply_to_message
    movies = SPELL_CHECK.get((query.message.chat.id, original.id)) if original else None
    if not movies:
        return await query.answer(script.OLD_MES, show_alert=True)#script change
    movie = movies[(int(movie_))]
    await query.answer(script.CHK_MOV_ALRT)#script change
    if query.message.chat.type != enums.ChatType.PRIVATE:
        await manual_filters(bot, query.message, text=movie)
    await apply_global_filter(bot, query.message, text=movie,
                              require_fixed=RANDOM_FSUB and query.message.chat.type == enums.ChatType.PRIVATE)
    files, offset, total_results, search_time = await get_search_results(
        movie, offset=0, filter=True, fast=True, return_time=True
    )
    if files:
        result = (movie, files, offset, total_results, search_time)
        await auto_filter(bot, query, result)
    else:
        result = await query.message.edit(script.MOV_NT_FND)
        _run_in_background(_delete_later(result, 10))


@Client.on_callback_query()
async def cb_handler(client: Client, query: CallbackQuery):
    if query.data.startswith('mongo:'):
        from plugins.mongo_sender import handle_mongo_callback

        return await handle_mongo_callback(client, query)
    if query.data.startswith('dedup:'):
        from plugins.catalog_duplicates import handle_duplicate_confirmation

        return await handle_duplicate_confirmation(client, query)
    if query.data == "close_data":
        await query.message.delete()
    elif query.data == "delallconfirm":
        userid = query.from_user.id
        chat_type = query.message.chat.type

        if chat_type == enums.ChatType.PRIVATE:
            grpid = await active_connection(str(userid))
            if grpid is not None:
                grp_id = grpid
                try:
                    chat = await client.get_chat(grpid)
                    title = chat.title
                except:
                    await query.message.edit_text("Make sure I'm present in your group!!", quote=True)
                    return await query.answer('Piracy Is Crime')
            else:
                await query.message.edit_text(
                    "I'm not connected to any groups!\nCheck /connections or connect to any groups",
                    quote=True
                )
                return await query.answer('THIS IS A OPEN SOURCE PROJECT SEARCH SHOBANAFILTERBOT IN GITHUB ')

        elif chat_type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
            grp_id = query.message.chat.id
            title = query.message.chat.title

        else:
            return await query.answer('Piracy Is Crime')

        st = await client.get_chat_member(grp_id, userid)
        if (st.status == enums.ChatMemberStatus.OWNER) or (str(userid) in ADMINS):
            await del_all(query.message, grp_id, title)
        else:
            await query.answer("You need to be Group Owner or an Auth User to do that!", show_alert=True)
    elif query.data == "delallcancel":
        userid = query.from_user.id
        chat_type = query.message.chat.type

        if chat_type == enums.ChatType.PRIVATE:
            await query.message.reply_to_message.delete()
            await query.message.delete()

        elif chat_type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
            grp_id = query.message.chat.id
            st = await client.get_chat_member(grp_id, userid)
            if (st.status == enums.ChatMemberStatus.OWNER) or (str(userid) in ADMINS):
                await query.message.delete()
                try:
                    await query.message.reply_to_message.delete()
                except:
                    pass
            else:
                await query.answer("That's not for you!!", show_alert=True)
    elif "groupcb" in query.data:
        await query.answer()

        group_id = query.data.split(":")[1]

        act = query.data.split(":")[2]
        hr = await client.get_chat(int(group_id))
        title = hr.title
        user_id = query.from_user.id

        if act == "":
            stat = "CONNECT"
            cb = "connectcb"
        else:
            stat = "DISCONNECT"
            cb = "disconnect"

        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"{stat}", callback_data=f"{cb}:{group_id}"),
             InlineKeyboardButton("DELETE", callback_data=f"deletecb:{group_id}")],
            [InlineKeyboardButton("BACK", callback_data="backcb")]
        ])

        await query.message.edit_text(
            f"Group Name : **{title}**\nGroup ID : `{group_id}`",
            reply_markup=keyboard,
            parse_mode=enums.ParseMode.MARKDOWN
        )
        return await query.answer('Piracy Is Crime')
    elif "connectcb" in query.data:
        await query.answer()

        group_id = query.data.split(":")[1]

        hr = await client.get_chat(int(group_id))

        title = hr.title

        user_id = query.from_user.id

        mkact = await make_active(str(user_id), str(group_id))

        if mkact:
            await query.message.edit_text(
                f"Connected to **{title}**",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        else:
            await query.message.edit_text('Some error occurred!!', parse_mode=enums.ParseMode.MARKDOWN)
        return await query.answer('Piracy Is Crime')
    elif "disconnect" in query.data:
        await query.answer()

        group_id = query.data.split(":")[1]

        hr = await client.get_chat(int(group_id))

        title = hr.title
        user_id = query.from_user.id

        mkinact = await make_inactive(str(user_id))

        if mkinact:
            await query.message.edit_text(
                f"Disconnected from **{title}**",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        else:
            await query.message.edit_text(
                f"Some error occurred!!",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        return await query.answer('Piracy Is Crime')
    elif "deletecb" in query.data:
        await query.answer()

        user_id = query.from_user.id
        group_id = query.data.split(":")[1]

        delcon = await delete_connection(str(user_id), str(group_id))

        if delcon:
            await query.message.edit_text(
                "Successfully deleted connection"
            )
        else:
            await query.message.edit_text(
                f"Some error occurred!!",
                parse_mode=enums.ParseMode.MARKDOWN
            )
        return await query.answer('Piracy Is Crime')
    elif query.data == "backcb":
        await query.answer()

        userid = query.from_user.id

        groupids = await all_connections(str(userid))
        if groupids is None:
            await query.message.edit_text(
                "There are no active connections!! Connect to some groups first.",
            )
            return await query.answer('Piracy Is Crime')
        buttons = []
        for groupid in groupids:
            try:
                ttl = await client.get_chat(int(groupid))
                title = ttl.title
                active = await if_active(str(userid), str(groupid))
                act = " - ACTIVE" if active else ""
                buttons.append(
                    [
                        InlineKeyboardButton(
                            text=f"{title}{act}", callback_data=f"groupcb:{groupid}:{act}"
                        )
                    ]
                )
            except:
                pass
        if buttons:
            await query.message.edit_text(
                "Your connected group details ;\n\n",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
    elif query.data.startswith('galert:'):
        _, index, key = query.data.split(':', 2)
        if index.isdecimal():
            rules, _ = await get_global_filters()
            rule = rules.get(key)
            if rule and 0 <= int(index) < len(rule[3]):
                return await query.answer(rule[3][int(index)], show_alert=True)
        return await query.answer('This alert is no longer available.', show_alert=True)
    elif "alertmessage" in query.data:
        grp_id = query.message.chat.id
        i = query.data.split(":")[1]
        keyword = query.data.split(":")[2]
        reply_text, btn, alerts, fileid = await find_filter(grp_id, keyword)
        if alerts is not None:
            alerts = ast.literal_eval(alerts)
            alert = alerts[int(i)]
            alert = alert.replace("\\n", "\n").replace("\\t", "\t")
            await query.answer(alert, show_alert=True)
    if query.data.startswith("file"):
        ident, file_id = query.data.split("#")
        if ident in ('files', 'files_'):
            ident = 'file'
        if RANDOM_FSUB:
            return await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
        files_ = await get_file_details(file_id)
        if not files_:
            return await query.answer('No such file exist.')
        files = files_[0]
        title = files.file_name
        size = get_size(files.file_size)
        f_caption = files.caption
        settings = await get_settings(query.message.chat.id)
        if CUSTOM_FILE_CAPTION:
            try:
                f_caption = CUSTOM_FILE_CAPTION.format(file_name='' if title is None else title,
                                                       file_size='' if size is None else size,
                                                       file_caption='' if f_caption is None else f_caption)
            except Exception as e:
                logger.exception(e)
            f_caption = f_caption
        if f_caption is None:
            f_caption = f"{files.file_name}"

        try:
            if not await is_subscribed(query.from_user.id, client):
                invite_links = await create_invite_links(client)
                first_link = next(iter(invite_links.values()), f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
                await query.answer(url=first_link)
                return
            elif settings['botpm']:
                await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
                return
            else:
                await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
        except UserIsBlocked:
            await query.answer('Unblock the bot mahn !', show_alert=True)
        except PeerIdInvalid:
            await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
        except Exception as e:
            await query.answer(url=f"https://t.me/{temp.U_NAME}?start={ident}_{file_id}")
    elif query.data.startswith("checksub"):
        if RANDOM_FSUB:
            from plugins.commands import checksub_callback

            return await checksub_callback(client, query)
        if not await is_subscribed(query.from_user.id, client):
            await query.answer("I Like Your Smartness, But Don't Be Oversmart", show_alert=True)
            return
        ident, file_id = query.data.split("#")
        files_ = await get_file_details(file_id)
        if not files_:
            return await query.answer('No such file exist.')
        files = files_[0]
        title = files.file_name
        size = get_size(files.file_size)
        f_caption = files.caption
        if CUSTOM_FILE_CAPTION:
            try:
                f_caption = CUSTOM_FILE_CAPTION.format(file_name='' if title is None else title,
                                                       file_size='' if size is None else size,
                                                       file_caption='' if f_caption is None else f_caption)
            except Exception as e:
                logger.exception(e)
                f_caption = f_caption
        if f_caption is None:
            f_caption = f"{title}"
        await query.answer()
        await client.send_cached_media(
            chat_id=query.from_user.id,
            file_id=file_id,
            caption=f_caption,
            protect_content=True if ident == 'checksubp' else False
        )
    elif query.data == "pages":
        await query.answer()
#ALERT FN IN SPELL CHECK FOR LANGAUGES TO KNOW HOW TO TYPE MOVIES esp english spell check goto adv spell check to check donot change the codes      
    elif query.data == "esp":
        await query.answer(text=script.ENG_SPELL, show_alert="true")
    elif query.data == "msp":
        await query.answer(text=script.MAL_SPELL, show_alert="true")
    elif query.data == "hsp":
        await query.answer(text=script.HIN_SPELL, show_alert="true")
    elif query.data == "tsp":
        await query.answer(text=script.TAM_SPELL, show_alert="true")
        
    elif query.data == "start":
        buttons = [[
            InlineKeyboardButton('ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘs', url=f'http://t.me/{temp.U_NAME}?startgroup=true')
            ],[
            InlineKeyboardButton('ʜᴇʟᴘ', callback_data='help'),
            InlineKeyboardButton('ᴀʙᴏᴜᴛ', callback_data='about')
        ],[
             InlineKeyboardButton(f'ᴏᴛᴛ ᴜᴘᴅᴀᴛᴇs​', url='https://t.me/new_ott_movies3'),
             InlineKeyboardButton(f'ᴍᴀɪɴ ᴄʜᴀɴɴᴇʟ', url='https://t.me/mn_movies2')
         ],[
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
            ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.START_TXT.format(query.from_user.mention, temp.U_NAME, temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
        await query.answer('Piracy Is Crime')
    elif query.data == "help":
        buttons = [[
            InlineKeyboardButton('◀️ Pʀᴇᴠ', callback_data='help_page_5'),
            InlineKeyboardButton('1/6', callback_data='pages'),
            InlineKeyboardButton('Nᴇxᴛ ▶️', callback_data='help_page_1')
        ], [
            InlineKeyboardButton('Mᴀɴᴜᴀʟ Fɪʟᴛᴇʀ', callback_data='manuelfilter'),
            InlineKeyboardButton('Aᴜᴛᴏ Fɪʟᴛᴇʀ', callback_data='autofilter')
        ], [
            InlineKeyboardButton('Cᴏɴɴᴇᴄᴛɪᴏɴ', callback_data='coct'),
            InlineKeyboardButton('Exᴛʀᴀ Tʜɪɴɢs', callback_data='extra')
        ], [
            InlineKeyboardButton('Hᴏᴍᴇ', callback_data='start'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=f"{script.HELP_TXT.format(query.from_user.mention)}\n\n{script.HELP_PAGES[0]}",
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data.startswith("help_page_"):
        try:
            page = int(query.data.rsplit("_", 1)[1])
        except ValueError:
            return await query.answer("Invalid help page", show_alert=True)

        total_pages = len(script.HELP_PAGES)
        if page < 0 or page >= total_pages:
            return await query.answer("Invalid help page", show_alert=True)

        prev_page = (page - 1) % total_pages
        next_page = (page + 1) % total_pages

        buttons = [[
            InlineKeyboardButton('◀️ Pʀᴇᴠ', callback_data=f'help_page_{prev_page}'),
            InlineKeyboardButton(f'{page + 1}/{total_pages}', callback_data='pages'),
            InlineKeyboardButton('Nᴇxᴛ ▶️', callback_data=f'help_page_{next_page}')
        ], [
            InlineKeyboardButton('Mᴀɴᴜᴀʟ Fɪʟᴛᴇʀ', callback_data='manuelfilter'),
            InlineKeyboardButton('Aᴜᴛᴏ Fɪʟᴛᴇʀ', callback_data='autofilter')
        ], [
            InlineKeyboardButton('Cᴏɴɴᴇᴄᴛɪᴏɴ', callback_data='coct'),
            InlineKeyboardButton('Exᴛʀᴀ Tʜɪɴɢs', callback_data='extra')
        ], [
            InlineKeyboardButton('Hᴏᴍᴇ', callback_data='start'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=f"{script.HELP_TXT.format(query.from_user.mention)}\n\n{script.HELP_PAGES[page]}",
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "about":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='start'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
            ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.ABOUT_TXT.format(temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "source":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='about'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.SOURCE_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "manuelfilter":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot'),
            InlineKeyboardButton('ʙᴜᴛᴛᴏɴ', callback_data='button')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.MANUELFILTER_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "button":
        buttons = [[
           InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.BUTTON_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "autofilter":
        buttons = [[
           InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.AUTOFILTER_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "coct":
        buttons = [[
             InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.CONNECTION_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "extra":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ᴀᴅᴍɪɴ', callback_data='admin'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.EXTRAMOD_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "admin":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await query.message.edit_text(
            text=script.ADMIN_TXT,
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "stats":
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('♻️', callback_data='rfrsh'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        total = await Media.count_documents()
        users = await db.total_users_count()
        chats = await db.total_chat_count()
        monsize = await db.get_db_size()
        if DATABASE_URI:
            free_value = max(0, (MONGO_DB_CAP_BYTES * max(MONGO_DB_COUNT, 1)) - monsize)
            free = get_size(free_value)
        else:
            if POSTGRES_STORAGE_LIMIT_BYTES > 0:
                free_value = max(0, POSTGRES_STORAGE_LIMIT_BYTES - monsize)
                free = get_size(free_value)
            else:
                free = "Plan based (set POSTGRES_STORAGE_LIMIT_BYTES)"
        monsize = get_size(monsize)
        await query.message.edit_text(
            text=script.STATUS_TXT.format(total, users, chats, monsize, free),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data == "rfrsh":
        await query.answer("Refreshing database stats")
        buttons = [[
            InlineKeyboardButton('ʙᴀᴄᴋ', callback_data='help'),
            InlineKeyboardButton('♻️', callback_data='rfrsh'),
            InlineKeyboardButton('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot')
        ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        total = await Media.count_documents()
        users = await db.total_users_count()
        chats = await db.total_chat_count()
        monsize = await db.get_db_size()
        if DATABASE_URI:
            free_value = max(0, (MONGO_DB_CAP_BYTES * max(MONGO_DB_COUNT, 1)) - monsize)
            free = get_size(free_value)
        else:
            if POSTGRES_STORAGE_LIMIT_BYTES > 0:
                free_value = max(0, POSTGRES_STORAGE_LIMIT_BYTES - monsize)
                free = get_size(free_value)
            else:
                free = "Plan based (set POSTGRES_STORAGE_LIMIT_BYTES)"
        monsize = get_size(monsize)
        await query.message.edit_text(
            text=script.STATUS_TXT.format(total, users, chats, monsize, free),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
    elif query.data.startswith("setgs"):
        ident, set_type, status, grp_id = query.data.split("#")
        grpid = await active_connection(str(query.from_user.id))

        if str(grp_id) != str(grpid):
            await query.message.edit("Your Active Connection Has Been Changed. Go To /settings.")
            return await query.answer('Piracy Is Crime')

        if status == "True":
            await save_group_settings(grpid, set_type, False)
        else:
            await save_group_settings(grpid, set_type, True)

        settings = await get_settings(grpid)

        if settings is not None:
            buttons = [
                [
                    InlineKeyboardButton('Filter Button',
                                         callback_data=f'setgs#button#{settings["button"]}#{str(grp_id)}'),
                    InlineKeyboardButton('Single' if settings["button"] else 'Double',
                                         callback_data=f'setgs#button#{settings["button"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('Bot PM', callback_data=f'setgs#botpm#{settings["botpm"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["botpm"] else '❌ No',
                                         callback_data=f'setgs#botpm#{settings["botpm"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('File Secure',
                                         callback_data=f'setgs#file_secure#{settings["file_secure"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["file_secure"] else '❌ No',
                                         callback_data=f'setgs#file_secure#{settings["file_secure"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('IMDB', callback_data=f'setgs#imdb#{settings["imdb"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["imdb"] else '❌ No',
                                         callback_data=f'setgs#imdb#{settings["imdb"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('Spell Check',
                                         callback_data=f'setgs#spell_check#{settings["spell_check"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["spell_check"] else '❌ No',
                                         callback_data=f'setgs#spell_check#{settings["spell_check"]}#{str(grp_id)}')
                ],
                [
                    InlineKeyboardButton('Welcome', callback_data=f'setgs#welcome#{settings["welcome"]}#{str(grp_id)}'),
                    InlineKeyboardButton('✅ Yes' if settings["welcome"] else '❌ No',
                                         callback_data=f'setgs#welcome#{settings["welcome"]}#{str(grp_id)}')
                ]
            ]
            reply_markup = InlineKeyboardMarkup(buttons)
            await query.message.edit_reply_markup(reply_markup)
    await query.answer('Piracy Is Crime')

def _run_in_background(coro):
    # Keep strong references until cleanup finishes, and avoid occupying a
    # Pyrogram dispatcher worker while a result remains visible.
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


async def _send_search_profile(message, stats, started_at):
    line = search_profile.summary(stats, started_at)
    if not line:
        return
    try:
        note = await message.reply_text(line, quote=True, disable_web_page_preview=True)
    except Exception:
        logger.exception("Failed to send the search profile")
        return
    _run_in_background(_delete_later(note, 120))


async def _delete_later(message, delay):
    try:
        await asyncio.sleep(delay)
        await message.delete()
    except Exception:
        logger.exception("Failed to delete expired message")


async def _expire_result(message, key, token):
    try:
        await _delete_later(message, 300)
    finally:
        # A newer search can reuse the same original message (spell check).
        if key is not None and _RESULT_TOKENS.get(key) is token:
            _RESULT_TOKENS.pop(key, None)
            BUTTONS.pop(key, None)


async def _expire_spell_check(message, key, movies):
    try:
        await _delete_later(message, 180)
    finally:
        if SPELL_CHECK.get(key) is movies:
            SPELL_CHECK.pop(key, None)


async def auto_filter(client, msg, spoll=False):
    search_stats = None
    search_started = None
    if not spoll:
        message = msg
        settings = await _search_settings(message.chat)
        if message.text.startswith("/"): return  # ignore commands
        if re.findall(r"((^\/|^,|^!|^\.|^[\U0001F600-\U000E007F]).*)", message.text):
            return
        if 2 < len(message.text) < 100:
            search = message.text
            search_stats = {} if search_profile.is_admin(message.from_user) else None
            search_started = search_profile.start()
            files, offset, total_results, search_time = await get_search_results(
                search.lower(), offset=0, filter=True, fast=True, return_time=True, stats=search_stats
            )
            if not files:
                if settings["spell_check"]:
                    return await advantage_spell_chok(client, msg)
                if message.chat.type == enums.ChatType.PRIVATE:
                    return await message.reply_text("No matching files found. Try another title.")
                return
        else:
            return
    else:
        settings = await _search_settings(msg.message.chat)
        message = msg.message.reply_to_message  # msg is CallbackQuery
        if len(spoll) == 5:
            search, files, offset, total_results, search_time = spoll
        else:
            search, files, offset, total_results = spoll
            search_time = 0

    cap_text, btn = _file_results(files, settings, separator="--")
    key = None
    if offset != "":
        key = f"{message.chat.id}-{message.id}"
        BUTTONS[key] = search
        req = message.from_user.id if message.from_user else 0
        btn.append([
            InlineKeyboardButton(text=f"📃 1/{math.ceil(int(total_results) / 10)}", callback_data="pages"),
            InlineKeyboardButton(text="NEXT ▶️", callback_data=f"next_{req}_{key}_{offset}")
        ])
    else:
        btn.append([InlineKeyboardButton(text="📃 1/1", callback_data="pages")])

    imdb_started = search_profile.start()
    imdb = await get_poster(search, file=(files[0]).file_name) if settings["imdb"] else None
    if search_stats is not None:
        if settings["imdb"]:
            search_stats["imdb_ms"] = search_profile.elapsed_ms(imdb_started)
        search_profile.log(message.from_user, search, search_stats, search_started, len(files))
    TEMPLATE = settings['template']
    if imdb:
        cap = TEMPLATE.format(
            query=search,
            title=imdb['title'],
            votes=imdb['votes'],
            aka=imdb["aka"],
            seasons=imdb["seasons"],
            box_office=imdb['box_office'],
            localized_title=imdb['localized_title'],
            kind=imdb['kind'],
            imdb_id=imdb["imdb_id"],
            cast=imdb["cast"],
            runtime=imdb["runtime"],
            countries=imdb["countries"],
            certificates=imdb["certificates"],
            languages=imdb["languages"],
            director=imdb["director"],
            writer=imdb["writer"],
            producer=imdb["producer"],
            composer=imdb["composer"],
            cinematographer=imdb["cinematographer"],
            music_team=imdb["music_team"],
            distributors=imdb["distributors"],
            release_date=imdb['release_date'],
            year=imdb['year'],
            genres=imdb['genres'],
            poster=imdb['poster'],
            plot=imdb['plot'],
            rating=imdb['rating'],
            url=imdb['url'],
            **locals()
        )
    else:
        mention = message.from_user.mention if message.from_user else "User"
        cap = script.RESULT_TXT.format(mention=mention, query=search)

    if imdb and imdb.get('poster'):
        try:
            delauto = await message.reply_photo(
                photo=imdb.get('poster'),
                caption=cap[:1024],
                reply_markup=InlineKeyboardMarkup(btn)
            )
            result_message = delauto
        except (MediaEmpty, PhotoInvalidDimensions, WebpageMediaEmpty):
            pic = imdb.get('poster')
            poster = pic.replace('.jpg', "._V1_UX360.jpg")
            delau = await message.reply_photo(
                photo=poster,
                caption=cap[:1024],
                reply_markup=InlineKeyboardMarkup(btn)
            )
            result_message = delau
        except Exception as e:
            logger.exception(e)
            audel = await message.reply_text(cap, reply_markup=InlineKeyboardMarkup(btn))
            result_message = audel
    else:
        if HYPER_MODE:
            autodel = await message.reply_text(
                cap_text,
                reply_markup=InlineKeyboardMarkup(btn),
                parse_mode=enums.ParseMode.MARKDOWN,
                disable_web_page_preview=True
            )
        else:
            autodel = await message.reply_text(cap, reply_markup=InlineKeyboardMarkup(btn))

        result_message = autodel

    token = object()
    if key is not None:
        _RESULT_TOKENS[key] = token
    _run_in_background(_expire_result(result_message, key, token))

    if search_stats is not None:
        # Owner/admin searches get the timing line right under the results too.
        _run_in_background(_send_search_profile(result_message, search_stats, search_started))

    if spoll:
        await msg.message.delete()

#SPELL CHECK RE EDITED BY GOUTHAMSER
async def advantage_spell_chok(client, msg):
    mv_id = msg.id
    mv_rqst = msg.text
    reqstr1 = msg.from_user.id if msg.from_user else 0
    query = re.sub(
        r"\b(pl(i|e)*?(s|z+|ease|se|ese|(e+)s(e)?)|((send|snd|giv(e)?|gib)(\sme)?)|movie(s)?|new|latest|br((o|u)h?)*|^h(e|a)?(l)*(o)*|mal(ayalam)?|t(h)?amil|file|that|find|und(o)*|kit(t(i|y)?)?o(w)?|thar(u)?(o)*w?|kittum(o)*|aya(k)*(um(o)*)?|full\smovie|any(one)|with\ssubtitle(s)?)",
        "", msg.text, flags=re.IGNORECASE)  # plis contribute some common words
    query = query.strip() + " movie"
    try:
        movies = await get_poster(mv_rqst, bulk=True)
    except Exception as e:
        logger.exception(e)
        # quote_plus percent-encodes unicode/emoji/newlines; Telegram rejects
        # raw non-ASCII button URLs with BUTTON_URL_INVALID.
        reqst_gle = quote_plus(mv_rqst)
        button = [[
                 InlineKeyboardButton('ENG', callback_data='esp'),
                 InlineKeyboardButton('MAL', callback_data='msp'),
                 InlineKeyboardButton('HIN', callback_data='hsp'),
                 InlineKeyboardButton('TAM', callback_data='tsp')
        ],[
                 InlineKeyboardButton('🔍 ɢᴏᴏɢʟᴇ 🔎', url=f"https://www.google.com/search?q={reqst_gle}")
             ]]
        
        k = await msg.reply_text(
            text=script.SPOLL_NOT_FND, #IN SCRIPT CHANGE DONOT CHANGE CODE
            reply_markup=InlineKeyboardMarkup(button),
            reply_to_message_id=msg.id
        )
        _run_in_background(_delete_later(k, 45))
        return
    movielist = []
    if not movies:
        # quote_plus percent-encodes unicode/emoji/newlines; Telegram rejects
        # raw non-ASCII button URLs with BUTTON_URL_INVALID.
        reqst_gle = quote_plus(mv_rqst)
        button = [[
                 InlineKeyboardButton('ENG', callback_data='esp'),
                 InlineKeyboardButton('MAL', callback_data='msp'),
                 InlineKeyboardButton('HIN', callback_data='hsp'),
                 InlineKeyboardButton('TAM', callback_data='tsp')
        ],[
                 InlineKeyboardButton('🔍 ɢᴏᴏɢʟᴇ 🔎', url=f"https://www.google.com/search?q={reqst_gle}")
             ]]
        
        k = await msg.reply_text(
            text=script.SPOLL_NOT_FND, 
            reply_markup=InlineKeyboardMarkup(button),
            reply_to_message_id=msg.id
        )
        _run_in_background(_delete_later(k, 60))
        return
    movielist = [movie.get('title') for movie in movies if movie.get('title')]
    if not movielist:
        return

    key = (msg.chat.id, mv_id)
    SPELL_CHECK[key] = movielist
    btn = [
        [
            InlineKeyboardButton(
                text=movie_name.strip(),
                callback_data=f"spol#{reqstr1}#{k}",
            )
        ]
        for k, movie_name in enumerate(movielist)
    ]
    btn.append([InlineKeyboardButton(text="✘ ᴄʟᴏsᴇ ✘", callback_data=f'spol#{reqstr1}#close_spellcheck')])
    spell_check_del = await msg.reply_text(
        text="<b>Sᴘᴇʟʟɪɴɢ Mɪꜱᴛᴀᴋᴇ Bʀᴏ ‼️\n\nᴅᴏɴ'ᴛ ᴡᴏʀʀʏ 😊 Cʜᴏᴏꜱᴇ ᴛʜᴇ ᴄᴏʀʀᴇᴄᴛ ᴏɴᴇ ʙᴇʟᴏᴡ 👇</b>",
        reply_markup=InlineKeyboardMarkup(btn),
        reply_to_message_id=msg.id
    )
    _run_in_background(_expire_spell_check(spell_check_del, key, movielist))



async def apply_global_filter(client, message, *, text=None, require_fixed=False):
    try:
        rules, patterns = await get_global_filters()
    except Exception:
        logger.exception('Could not load global filters; continuing to catalog search')
        return False
    name = text if text is not None else message.text
    key = next((key for pattern, key in patterns if pattern.search(name or '')), None)
    if key is None:
        return False

    if require_fixed and not await is_subscribed(message.chat.id, client):
        # PM global replies can contain media. Do not let public catalog
        # browsing bypass the fixed check for these replies.
        return False
    reply, rows, file_id, _ = rules[key]
    reply = reply.replace("\\n", "\n").replace("\\t", "\t")
    options = {
        'parse_mode': enums.ParseMode.HTML,
        'reply_markup': InlineKeyboardMarkup([[InlineKeyboardButton(**b) for b in row] for row in rows]) if rows else None,
        'reply_to_message_id': message.reply_to_message.id if message.reply_to_message else message.id,
    }
    try:
        if file_id:
            settings = await _search_settings(message.chat)
            await client.send_cached_media(message.chat.id, file_id, caption=reply,
                                           protect_content=settings['file_secure'], **options)
        else:
            await client.send_message(message.chat.id, reply, disable_web_page_preview=True, **options)
    except Exception:
        logger.exception('Could not send global filter reply; continuing to catalog search')
        return False
    return True


async def manual_filters(client, message, text=False):
    group_id = message.chat.id
    name = text or message.text
    reply_id = message.reply_to_message.id if message.reply_to_message else message.id
    keywords = await get_filters(group_id)
    for keyword in reversed(sorted(keywords, key=len)):
        pattern = r"( |^|[^\w])" + re.escape(keyword) + r"( |$|[^\w])"
        if re.search(pattern, name, flags=re.IGNORECASE):
            reply_text, btn, alert, fileid = await find_filter(group_id, keyword)

            if reply_text:
                reply_text = reply_text.replace("\\n", "\n").replace("\\t", "\t")

            if btn is not None:
                try:
                    if fileid == "None":
                        if btn == "[]":
                            await client.send_message(
                                group_id, 
                                reply_text, 
                                disable_web_page_preview=True,
                                reply_to_message_id=reply_id)
                        else:
                            button = eval(btn)
                            await client.send_message(
                                group_id,
                                reply_text,
                                disable_web_page_preview=True,
                                reply_markup=InlineKeyboardMarkup(button),
                                reply_to_message_id=reply_id
                            )
                    elif btn == "[]":
                        await client.send_cached_media(
                            group_id,
                            fileid,
                            caption=reply_text or "",
                            reply_to_message_id=reply_id
                        )
                    else:
                        button = eval(btn)
                        await message.reply_cached_media(
                            fileid,
                            caption=reply_text or "",
                            reply_markup=InlineKeyboardMarkup(button),
                            reply_to_message_id=reply_id
                        )
                except Exception as e:
                    logger.exception(e)
                break
    else:
        return False
