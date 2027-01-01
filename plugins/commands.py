import os
import logging
import random
import asyncio
from Script import script
from pyrogram import Client, filters, enums
from pyrogram.errors import ChatAdminRequired, FloodWait, MessageNotModified
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from database.ia_filterdb import Media, get_file_details, normalize_file_id
from database.users_chats_db import db
from info import CHANNELS, ADMINS, LOG_CHANNEL, PICS, BATCH_FILE_CAPTION, CUSTOM_FILE_CAPTION, PROTECT_CONTENT, FILE_CHANNELS, FILE_CHANNEL_SENDING_MODE, FILE_AUTO_DELETE_SECONDS, RANDOM_FSUB
from utils import get_settings, get_size, is_subscribed, save_group_settings, temp, create_invite_links, get_chat_join_link, run_in_background, styled_button, append_file_group_links, file_link_buttons, get_fixed_request_group_link, group_setup_notice
from database.connections_mdb import active_connection
from plugins.pm_filter import search_in_pm
from plugins.random_fsub import file_requirements, retry_file_button
import re
import json
from pyrogram.types import Message
import base64
logger = logging.getLogger(__name__)

BATCH_FILES = {}

# Add these imports at the top of your file
import random

AUTO_DELETE_SECONDS = 15

async def _group_search_notice(message):
    """Plain-text search readiness notice for the group /start reply.

    Checks only two known facts: BotFather Group Privacy state captured
    at startup (temp.CAN_READ_ALL_GROUP_MESSAGES) and whether this bot is
    an admin in *this* group. Fail-safe: any API error -> unknown notice.
    """
    is_admin = None
    if temp.ME:
        try:
            member = await message.chat.get_member(temp.ME)
            status = getattr(member, "status", None)
            is_admin = status in (
                enums.ChatMemberStatus.ADMINISTRATOR,
                enums.ChatMemberStatus.OWNER,
            )
        except Exception:
            logger.debug(
                "Could not check bot admin status in chat %s",
                getattr(message.chat, "id", "?"),
                exc_info=True,
            )
    return group_setup_notice(
        getattr(temp, "CAN_READ_ALL_GROUP_MESSAGES", None), is_admin
    )


async def _log_new_user(client, user_id, mention):
    try:
        await client.send_message(LOG_CHANNEL, script.LOG_TEXT_P.format(user_id, mention))
    except Exception:
        logger.exception("Failed to log new user %s", user_id)


async def _register_group(client, message):
    if await db.get_chat(message.chat.id):
        return
    try:
        total = await client.get_chat_members_count(message.chat.id)
    except Exception:
        logger.exception("Failed to count members for %s", message.chat.id)
        total = "Unknown"
    try:
        await client.send_message(
            LOG_CHANNEL,
            script.LOG_TEXT_G.format(message.chat.title, message.chat.id, total, "Unknown"),
        )
    except Exception:
        logger.exception("Failed to log group %s", message.chat.id)
    await db.add_chat(message.chat.id, message.chat.title)


# Helper function to create buttons for the user notification message.
# The OTT/Movie Group buttons belong on the file-channel file message itself
# (see send_file_to_user), so this notification only carries Join/View File.
async def create_file_buttons(client, sent_message):
    buttons = []
    
    # Create message link
    if sent_message.chat.username:
        message_link = f"https://t.me/{sent_message.chat.username}/{sent_message.id}"
    else:
        channel_id = str(sent_message.chat.id).replace('-100', '')
        message_link = f"https://t.me/c/{channel_id}/{sent_message.id}"
    
    # Create invite link only for this channel
    try:
        chat = await client.get_chat(sent_message.chat.id)
        if chat.username:
            invite_link = f"https://t.me/{chat.username}"
        else:
            invite_link = await get_chat_join_link(client, sent_message.chat.id, purpose="file_channel", creates_join_request=False)

        if invite_link:
            buttons.append([styled_button("📢 Join Channel", url=invite_link, style="primary")])
        buttons.append([styled_button("🔗 View File", url=message_link, style="success")])
    except Exception as e:
        logger.error(f"Error creating invite: {e}")
        buttons.append([styled_button("🔗 View File", url=message_link, style="success")])
    
    return InlineKeyboardMarkup(buttons)

# Auto-delete helpers
async def auto_delete_message(client, message, delay):
    await asyncio.sleep(delay)
    try:
        await message.delete()
    except Exception as e:
        logger.error(f"Error deleting message: {e}")

async def auto_delete_file(client, message, delay):
    await asyncio.sleep(delay)
    try:
        await message.delete()
        logger.info(f"Deleted file from channel {message.chat.id}")
    except Exception as e:
        logger.error(f"Error deleting file: {e}")

async def send_file_to_user(client, user_id, file_id, protect_content_flag, file_name=None, file_size=None, file_caption=None, requester_mention=None):
    caption = None
    reply_markup = None
    try:
        # Generate proper caption
        if CUSTOM_FILE_CAPTION:
            try:
                caption = CUSTOM_FILE_CAPTION.format(
                    file_name=file_name if file_name else "",
                    file_size=file_size if file_size else "",
                    file_caption=file_caption if file_caption else ""
                )
            except Exception as e:
                logger.error(f"Error formatting caption: {e}")
                caption = file_caption if file_caption else file_name
        else:
            caption = file_caption if file_caption else file_name

        if requester_mention:
            mention_line = f"Requested by: {requester_mention}"
            caption = f"{mention_line}\n\n{caption}" if caption else mention_line

        # Movie-group links in the caption blockquote + colourful link buttons.
        group2_link = await get_fixed_request_group_link(client)
        caption = append_file_group_links(caption, group2_link)
        reply_markup = file_link_buttons(group2_link)

        # File sending logic with channel support
        if FILE_CHANNEL_SENDING_MODE and FILE_CHANNELS:
            channel_id = random.choice(FILE_CHANNELS)
            sent_message = await client.send_cached_media(
                chat_id=channel_id,
                file_id=file_id,
                caption=caption,
                protect_content=protect_content_flag,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=file_link_buttons(group2_link)
            )
            # Schedule auto-delete for channel file
            asyncio.create_task(auto_delete_file(client, sent_message, FILE_AUTO_DELETE_SECONDS))

            # Notification buttons only (Join/View File). The OTT/Movie Group
            # buttons are attached to the file-channel message sent above.
            reply_markup = await create_file_buttons(client, sent_message)

            # Notify user with auto-delete
            user_msg = await client.send_message(
                chat_id=user_id,
                text="<blockquote>✅ <b>Your file is ready!</b>\nJoin the channel to view your file 👇</blockquote>",
                protect_content=True,
                reply_markup=reply_markup,
                parse_mode=enums.ParseMode.HTML
            )
            asyncio.create_task(auto_delete_message(client, user_msg, AUTO_DELETE_SECONDS))
        else:
            # Fallback to direct send with caption + link buttons
            await client.send_cached_media(
                chat_id=user_id,
                file_id=file_id,
                caption=caption,
                protect_content=protect_content_flag,
                parse_mode=enums.ParseMode.HTML,
                reply_markup=reply_markup,
            )
    except Exception as e:
        logger.error(f"File send error: {e}")
        # Fallback to direct send if channel send fails
        await client.send_cached_media(
            chat_id=user_id,
            file_id=file_id,
            caption=caption if caption else (file_caption if file_caption else file_name),
            protect_content=protect_content_flag,
            parse_mode=enums.ParseMode.HTML,
            reply_markup=reply_markup,
        )

async def _rotating_prompt(client, user_id, file_id, protected, *, payload=None):
    buttons = await file_requirements(client, user_id, file_id)
    if buttons is None:
        return None
    buttons.append([retry_file_button(file_id, protected, payload)])
    return InlineKeyboardMarkup(buttons)


_ROTATING_PROMPT_TEXT = f"{script.FSUB_PROMPT_TXT}\n\nAfter joining/requesting, tap 🔄 Try Again 👇"


@Client.on_callback_query(filters.regex(r'^checksubp#') | filters.regex(r'^checksub#'))
async def checksub_callback(client, callback_query):
    # Extract data from callback
    data = callback_query.data
    pre, file_id = data.split('#', 1)
    user_id = callback_query.from_user.id
    protect_content_flag = True if pre == 'checksubp' else False

    # Get file details for caption
    files = await get_file_details(file_id)
    file_details = files[0] if files else None
    
    # Keep the legacy retry gate unchanged unless rotating FSUB is enabled.
    if RANDOM_FSUB:
        if not file_details:
            return await callback_query.answer('No such file exists.', show_alert=True)
        prompt = await _rotating_prompt(client, user_id, file_id, protect_content_flag)
        if prompt is not None:
            try:
                await callback_query.edit_message_text(_ROTATING_PROMPT_TEXT, reply_markup=prompt, parse_mode=enums.ParseMode.HTML)
            except MessageNotModified:
                pass
            return await callback_query.answer('Complete the remaining requirements.', show_alert=True)
        subscribed = True
    else:
        subscribed = await is_subscribed(user_id, client)
    if subscribed:
        try:
            # Use helper function to send file via channels with proper caption
            await send_file_to_user(
                client=client,
                user_id=user_id,
                file_id=file_id,
                protect_content_flag=protect_content_flag,
                file_name=file_details.file_name if file_details else None,
                file_size=get_size(file_details.file_size) if file_details else None,
                file_caption=file_details.caption if file_details else None,
                requester_mention=callback_query.from_user.mention if callback_query.from_user else None
            )
            await callback_query.message.delete()
        except Exception as e:
            logger.error(f"File send error in callback: {e}")
            await callback_query.answer("Failed to send file. Please try again later.", show_alert=True)
    else:
        # Resend subscription prompt
        links = await create_invite_links(client)
        btn = [[styled_button("📩 Request to Join", url=url, style="success")] for url in links.values()]
        btn.append([styled_button("🔄 Try Again", callback_data=data, style="primary")])
        await callback_query.edit_message_text(
            text=_ROTATING_PROMPT_TEXT,
            reply_markup=InlineKeyboardMarkup(btn),
            parse_mode=enums.ParseMode.HTML
        )

@Client.on_message(filters.command("start") & filters.incoming)
async def start(client, message):
    if message.chat.type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
        buttons = [
              [
                  styled_button(f'ᴏᴛᴛ ᴜᴘᴅᴀᴛᴇs​', url='https://t.me/movie_ottupdates', style='primary'),
                  styled_button(f'ᴍᴀɪɴ ᴄʜᴀɴɴᴇʟ', url='https://t.me/mn_movies2', style='danger'),
                  styled_button('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot', style='success')
         ]
            ]
        reply_markup = InlineKeyboardMarkup(buttons)
        text = script.START_TXT.format(message.from_user.mention if message.from_user else message.chat.title, temp.U_NAME, temp.B_NAME)
        text += "\n\n" + await _group_search_notice(message)
        await message.reply(text, reply_markup=reply_markup, parse_mode=enums.ParseMode.HTML)
        run_in_background(_register_group(client, message))
        return
    if not await db.is_user_exist(message.from_user.id):
        await db.add_user(message.from_user.id, message.from_user.first_name)
        run_in_background(_log_new_user(client, message.from_user.id, message.from_user.mention))
    if len(message.command) != 2:
        buttons = [[
            styled_button('ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘs', url=f'http://t.me/{temp.U_NAME}?startgroup=true', style='primary')
            ],[
            styled_button('ʜᴇʟᴘ', callback_data='help', style='success'),
            styled_button('ᴀʙᴏᴜᴛ', callback_data='about', style='danger')
        ], [
             styled_button(f'ᴏᴛᴛ ᴜᴘᴅᴀᴛᴇs​', url='https://t.me/movie_ottupdates', style='primary'),
             styled_button(f'ᴍᴀɪɴ ᴄʜᴀɴɴᴇʟ', url='https://t.me/mn_movies2', style='danger')
        ],[
            styled_button('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot', style='success')
         ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await message.reply_photo(
            photo=random.choice(PICS),
            caption=script.START_TXT.format(message.from_user.mention, temp.U_NAME, temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
        return
    if len(message.command) == 2 and message.command[1].startswith('mntgx'):
        payload = message.command[1]
        if '_' in payload:
            searches = payload.split('_', 1)[1]
        elif '-' in payload:
            searches = payload.split('-', 1)[1]
        else:
            searches = ''
        search = searches.replace('-', ' ').replace('_', ' ').strip()
        if search:
            message.text = search
            await search_in_pm(client, message)
        return

    payload = message.command[1]
    # For catalog links, evaluate both gates together so the initial prompt
    # can show fixed channels first and the rotating request link second.
    rotating_catalog = RANDOM_FSUB and payload not in ('subscribe', 'error', 'okay', 'help') and not payload.startswith(('BATCH-', 'DSTORE-'))
    if not rotating_catalog and not await is_subscribed(message.from_user.id, client):
        links = await create_invite_links(client)
        btn = [[styled_button("📩 Request to Join", url=url, style="success")] for url in links.values()]

        if len(message.command) == 2:
            try:
                kk, file_id = message.command[1].split("_", 1)
                pre = 'checksubp' if kk == 'filep' else 'checksub'
                btn.append([styled_button("🔄 Try Again", callback_data=f"{pre}#{file_id}", style="primary")])
            except (IndexError, ValueError):
                btn.append([styled_button("🔄 Try Again", url=f"https://t.me/{temp.U_NAME}?start={message.command[1]}", style="primary")])
        
        await client.send_message(
            chat_id=message.from_user.id,
            text=_ROTATING_PROMPT_TEXT,
            reply_markup=InlineKeyboardMarkup(btn),
            parse_mode=enums.ParseMode.HTML
        )
        return
    if len(message.command) == 2 and message.command[1] in ["subscribe", "error", "okay", "help"]:
        buttons = [[
            styled_button('ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘs', url=f'http://t.me/{temp.U_NAME}?startgroup=true', style='primary')
            ],[
            styled_button('ʜᴇʟᴘ', callback_data='help', style='success'),
            styled_button('ᴀʙᴏᴜᴛ', callback_data='about', style='danger')
        ],[
             styled_button(f'ᴏᴛᴛ ᴜᴘᴅᴀᴛᴇs​', url='https://t.me/movie_ottupdates', style='primary'),
             styled_button(f'ᴍᴀɪɴ ᴄʜᴀɴɴᴇʟ', url='https://t.me/mn_movies2', style='danger')
        ],[
            styled_button('ʀᴇᴘᴏ', url='https://github.com/mn-bots/ShobanaFilterBot', style='success')
         ]]
        reply_markup = InlineKeyboardMarkup(buttons)
        await message.reply_photo(
            photo=random.choice(PICS),
            caption=script.START_TXT.format(message.from_user.mention, temp.U_NAME, temp.B_NAME),
            reply_markup=reply_markup,
            parse_mode=enums.ParseMode.HTML
        )
        return
    
    data = message.command[1]
    try:
        pre, file_id = data.split('_', 1)
    except:
        file_id = data
        pre = ""
    if data.split("-", 1)[0] == "BATCH":
        sts = await message.reply("Please wait")
        file_id = data.split("-", 1)[1]
        msgs = BATCH_FILES.get(file_id)
        if not msgs:
            file = await client.download_media(file_id)
            try: 
                with open(file) as file_data:
                    msgs=json.loads(file_data.read())
            except:
                await sts.edit("FAILED")
                return await client.send_message(LOG_CHANNEL, "UNABLE TO OPEN FILE.")
            os.remove(file)
            BATCH_FILES[file_id] = msgs
        group2_link = await get_fixed_request_group_link(client)
        for msg in msgs:
            title = msg.get("title")
            size=get_size(int(msg.get("size", 0)))
            f_caption=msg.get("caption", "")
            if BATCH_FILE_CAPTION:
                try:
                    f_caption=BATCH_FILE_CAPTION.format(file_name= '' if title is None else title, file_size='' if size is None else size, file_caption='' if f_caption is None else f_caption)
                except Exception as e:
                    logger.exception(e)
                    f_caption=f_caption
            if f_caption is None:
                f_caption = f"{title}"
            f_caption = append_file_group_links(f_caption, group2_link)
            try:
                await client.send_cached_media(
                    chat_id=message.from_user.id,
                    file_id=msg.get("file_id"),
                    caption=f_caption,
                    protect_content=msg.get('protect', False),
                    parse_mode=enums.ParseMode.HTML,
                    reply_markup=file_link_buttons(group2_link),
                    )
            except FloodWait as e:
                await asyncio.sleep(e.x)
                logger.warning(f"Floodwait of {e.x} sec.")
                await client.send_cached_media(
                    chat_id=message.from_user.id,
                    file_id=msg.get("file_id"),
                    caption=f_caption,
                    protect_content=msg.get('protect', False),
                    parse_mode=enums.ParseMode.HTML,
                    reply_markup=file_link_buttons(group2_link),
                    )
            except Exception as e:
                logger.warning(e, exc_info=True)
                continue
            await asyncio.sleep(1) 
        await sts.delete()
        return
    elif data.split("-", 1)[0] == "DSTORE":
        sts = await message.reply("Please wait")
        b_string = data.split("-", 1)[1]
        decoded = (base64.urlsafe_b64decode(b_string + "=" * (-len(b_string) % 4))).decode("ascii")
        try:
            f_msg_id, l_msg_id, f_chat_id, protect = decoded.split("_", 3)
        except:
            f_msg_id, l_msg_id, f_chat_id = decoded.split("_", 2)
            protect = "/pbatch" if PROTECT_CONTENT else "batch"
        diff = int(l_msg_id) - int(f_msg_id)
        group2_link = await get_fixed_request_group_link(client)
        async for msg in client.iter_messages(int(f_chat_id), int(l_msg_id), int(f_msg_id)):
            if msg.media:
                media = getattr(msg, msg.media.value)
                if BATCH_FILE_CAPTION:
                    try:
                        f_caption=BATCH_FILE_CAPTION.format(file_name=getattr(media, 'file_name', ''), file_size=getattr(media, 'file_size', ''), file_caption=getattr(msg, 'caption', ''))
                    except Exception as e:
                        logger.exception(e)
                        f_caption = getattr(msg, 'caption', '')
                else:
                    media = getattr(msg, msg.media.value)
                    file_name = getattr(media, 'file_name', '')
                    f_caption = getattr(msg, 'caption', file_name)
                f_caption = append_file_group_links(f_caption, group2_link)
                try:
                    await msg.copy(message.chat.id, caption=f_caption, protect_content=True if protect == "/pbatch" else False, parse_mode=enums.ParseMode.HTML, reply_markup=file_link_buttons(group2_link))
                except FloodWait as e:
                    await asyncio.sleep(e.x)
                    await msg.copy(message.chat.id, caption=f_caption, protect_content=True if protect == "/pbatch" else False, parse_mode=enums.ParseMode.HTML, reply_markup=file_link_buttons(group2_link))
                except Exception as e:
                    logger.exception(e)
                    continue
            elif msg.empty:
                continue
            else:
                try:
                    await msg.copy(message.chat.id, protect_content=True if protect == "/pbatch" else False)
                except FloodWait as e:
                    await asyncio.sleep(e.x)
                    await msg.copy(message.chat.id, protect_content=True if protect == "/pbatch" else False)
                except Exception as e:
                    logger.exception(e)
                    continue
            await asyncio.sleep(1) 
        return await sts.delete()
        

    files_ = await get_file_details(file_id)           
    if not files_:
        try:
            decoded = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("ascii")
            pre, file_id = decoded.split("_", 1)
        except ValueError:
            return await message.reply('No such file exist.')
        protect_content_flag = pre == 'filep'
        if rotating_catalog:
            prompt = await _rotating_prompt(client, message.from_user.id, file_id, protect_content_flag, payload=data)
            if prompt is not None:
                return await message.reply_text(_ROTATING_PROMPT_TEXT, reply_markup=prompt, parse_mode=enums.ParseMode.HTML)
        try:
            # Use helper function for consistent file sending
            await send_file_to_user(
                client=client,
                user_id=message.from_user.id,
                file_id=file_id,
                protect_content_flag=protect_content_flag
            )
            return
        except:
            pass
        return await message.reply('No such file exist.')
    if rotating_catalog:
        prompt = await _rotating_prompt(client, message.from_user.id, file_id, pre == 'filep')
        if prompt is not None:
            return await message.reply_text(_ROTATING_PROMPT_TEXT, reply_markup=prompt, parse_mode=enums.ParseMode.HTML)
    files = files_[0]
    title = files.file_name
    size=get_size(files.file_size)
    f_caption=files.caption
    if CUSTOM_FILE_CAPTION:
        try:
            f_caption=CUSTOM_FILE_CAPTION.format(file_name= '' if title is None else title, file_size='' if size is None else size, file_caption='' if f_caption is None else f_caption)
        except Exception as e:
            logger.exception(e)
            f_caption=f_caption
    if f_caption is None:
        f_caption = f"{files.file_name}"
    
    protect_content_flag = True if pre == 'filep' else False
    
    # Use helper function for consistent file sending - FIXED: Removed 'caption' parameter
    await send_file_to_user(
        client=client,
        user_id=message.from_user.id,
        file_id=file_id,
        protect_content_flag=protect_content_flag,
        file_name=title,
        file_size=size,
        file_caption=f_caption
    )
                    


async def build_fsub_details_text(client) -> str:
    channels = await db.get_auth_channels()
    if not channels:
        return "No FSUB chats configured."

    lines = ["<b>Current FSUB Chats</b>"]
    for cid in channels:
        try:
            chat = await client.get_chat(int(cid))
            title = chat.title or chat.first_name or "Unknown"
            link = await get_chat_join_link(client, int(cid), purpose="fsub")
            if not link:
                link = "unavailable"
            lines.append(f"\n• <b>{title}</b>\nID: <code>{cid}</code>\nLink: {link}")
        except Exception:
            lines.append(f"\n• ID: <code>{cid}</code>\nLink: unavailable")
    return "\n".join(lines)

def is_admin(user) -> bool:
    return (
        user.id in ADMINS or
        (f"@{user.username}" in ADMINS if user.username else False)
    )

@Client.on_message(filters.command("fsub") & filters.private)
async def set_auth_channels(client, message: Message):
    user = message.from_user
    if not is_admin(user):
        return await message.reply("🚫 You are not authorized to use this command.")

    args = message.text.split()[1:]
    if not args:
        return await message.reply("Usage: /fsub (channel_id1) (channel_id2) ...")

    try:
        channels = [int(cid) for cid in args]
        await db.set_auth_channels(channels)
        await message.reply(f"✅ AUTH_CHANNELs updated:\n{channels}")
    except ValueError:
        await message.reply("❌ Invalid channel IDs. Use numeric Telegram chat IDs.")

@Client.on_message(filters.command('channel') & filters.user(ADMINS))
async def channel_info(bot, message):
           
    """Send basic information of channel"""
    if isinstance(CHANNELS, (int, str)):
        channels = [CHANNELS]
    elif isinstance(CHANNELS, list):
        channels = CHANNELS
    else:
        raise ValueError("Unexpected type of CHANNELS")

    text = '📑 **Indexed channels/groups**\n'
    for channel in channels:
        chat = await bot.get_chat(channel)
        if chat.username:
            text += '\n@' + chat.username
        else:
            text += '\n' + chat.title or chat.first_name

    text += f'\n\n**Total:** {len(CHANNELS)}'

    if len(text) < 4096:
        await message.reply(text)
    else:
        file = 'Indexed channels.txt'
        with open(file, 'w') as f:
            f.write(text)
        await message.reply_document(file)
        os.remove(file)


@Client.on_message(filters.command('logs') & filters.user(ADMINS))
async def log_file(bot, message):
    """Send log file"""
    try:
        await message.reply_document('TelegramBot.txt')
    except Exception as e:
        await message.reply(str(e))

@Client.on_message(filters.command('delete') & filters.user(ADMINS))
async def delete(bot, message):
    """Delete file from database"""
    reply = message.reply_to_message
    if reply and reply.media:
        msg = await message.reply("Processing...⏳", quote=True)
    else:
        await message.reply('Reply to file with /delete which you want to delete', quote=True)
        return

    for file_type in ("document", "video", "audio"):
        media = getattr(reply, file_type, None)
        if media is not None:
            break
    else:
        await msg.edit('This is not supported file format')
        return
    
    file_id = normalize_file_id(media.file_id)

    result = await Media.collection.delete_one({
        '_id': file_id,
    })
    if result.deleted_count:
        await msg.edit('File is successfully deleted from database')
    else:
        file_name = re.sub(r"(_|\-|\.|\+)", " ", str(media.file_name))
        result = await Media.collection.delete_many({
            'file_name': file_name,
            'file_size': media.file_size,
            'mime_type': media.mime_type
            })
        if result.deleted_count:
            await msg.edit('File is successfully deleted from database')
        else:
            result = await Media.collection.delete_many({
                'file_name': media.file_name,
                'file_size': media.file_size,
                'mime_type': media.mime_type
            })
            if result.deleted_count:
                await msg.edit('File is successfully deleted from database')
            else:
                await msg.edit('File not found in database')


@Client.on_message(filters.command('deleteall') & filters.user(ADMINS))
async def delete_all_index(bot, message):
    await message.reply_text(
        'This will delete all indexed files.\nDo you want to continue??',
        reply_markup=InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text="YES", callback_data="autofilter_delete"
                    )
                ],
                [
                    InlineKeyboardButton(
                        text="CANCEL", callback_data="close_data"
                    )
                ],
            ]
        ),
        quote=True,
    )


@Client.on_callback_query(filters.regex(r'^autofilter_delete'))
async def delete_all_index_confirm(bot, message):
    await Media.collection.drop()
    await message.answer('Piracy Is Crime')
    await message.message.edit('Succesfully Deleted All The Indexed Files.')


@Client.on_message(filters.command('settings'))
async def settings(client, message):
    userid = message.from_user.id if message.from_user else None
    if not userid:
        return await message.reply(f"You are anonymous admin. Use /connect {message.chat.id} in PM")
    chat_type = message.chat.type

    if chat_type == enums.ChatType.PRIVATE:
        grpid = await active_connection(str(userid))
        if grpid is not None:
            grp_id = grpid
            try:
                chat = await client.get_chat(grpid)
                title = chat.title
            except:
                await message.reply_text("Make sure I'm present in your group!!", quote=True)
                return
        else:
            await message.reply_text("I'm not connected to any groups!", quote=True)
            return

    elif chat_type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
        grp_id = message.chat.id
        title = message.chat.title

    else:
        return

    st = await client.get_chat_member(grp_id, userid)
    if (
            st.status != enums.ChatMemberStatus.ADMINISTRATOR
            and st.status != enums.ChatMemberStatus.OWNER
            and str(userid) not in ADMINS
    ):
        return

    settings = await get_settings(grp_id)

    if settings is not None:
        buttons = [
            [
                InlineKeyboardButton(
                    'Filter Button',
                    callback_data=f'setgs#button#{settings["button"]}#{grp_id}',
                ),
                InlineKeyboardButton(
                    'Single' if settings["button"] else 'Double',
                    callback_data=f'setgs#button#{settings["button"]}#{grp_id}',
                ),
            ],
            [
                InlineKeyboardButton(
                    'Bot PM',
                    callback_data=f'setgs#botpm#{settings["botpm"]}#{grp_id}',
                ),
                InlineKeyboardButton(
                    '✅ Yes' if settings["botpm"] else '❌ No',
                    callback_data=f'setgs#botpm#{settings["botpm"]}#{grp_id}',
                ),
            ],
            [
                InlineKeyboardButton(
                    'File Secure',
                    callback_data=f'setgs#file_secure#{settings["file_secure"]}#{grp_id}',
                ),
                InlineKeyboardButton(
                    '✅ Yes' if settings["file_secure"] else '❌ No',
                    callback_data=f'setgs#file_secure#{settings["file_secure"]}#{grp_id}',
                ),
            ],
            [
                InlineKeyboardButton(
                    'IMDB',
                    callback_data=f'setgs#imdb#{settings["imdb"]}#{grp_id}',
                ),
                InlineKeyboardButton(
                    '✅ Yes' if settings["imdb"] else '❌ No',
                    callback_data=f'setgs#imdb#{settings["imdb"]}#{grp_id}',
                ),
            ],
            [
                InlineKeyboardButton(
                    'Spell Check',
                    callback_data=f'setgs#spell_check#{settings["spell_check"]}#{grp_id}',
                ),
                InlineKeyboardButton(
                    '✅ Yes' if settings["spell_check"] else '❌ No',
                    callback_data=f'setgs#spell_check#{settings["spell_check"]}#{grp_id}',
                ),
            ],
            [
                InlineKeyboardButton(
                    'Welcome',
                    callback_data=f'setgs#welcome#{settings["welcome"]}#{grp_id}',
                ),
                InlineKeyboardButton(
                    '✅ Yes' if settings["welcome"] else '❌ No',
                    callback_data=f'setgs#welcome#{settings["welcome"]}#{grp_id}',
                ),
            ],
        ]

        reply_markup = InlineKeyboardMarkup(buttons)

        await message.reply_text(
            text=f"<b>Change Your Settings for {title} As Your Wish ⚙</b>",
            reply_markup=reply_markup,
            disable_web_page_preview=True,
            parse_mode=enums.ParseMode.HTML,
            reply_to_message_id=message.id
        )



@Client.on_message(filters.command('set_template'))
async def save_template(client, message):
    sts = await message.reply("Checking template")
    userid = message.from_user.id if message.from_user else None
    if not userid:
        return await message.reply(f"You are anonymous admin. Use /connect {message.chat.id} in PM")
    chat_type = message.chat.type

    if chat_type == enums.ChatType.PRIVATE:
        grpid = await active_connection(str(userid))
        if grpid is not None:
            grp_id = grpid
            try:
                chat = await client.get_chat(grpid)
                title = chat.title
            except:
                await message.reply_text("Make sure I'm present in your group!!", quote=True)
                return
        else:
            await message.reply_text("I'm not connected to any groups!", quote=True)
            return

    elif chat_type in [enums.ChatType.GROUP, enums.ChatType.SUPERGROUP]:
        grp_id = message.chat.id
        title = message.chat.title

    else:
        return

    st = await client.get_chat_member(grp_id, userid)
    if (
            st.status != enums.ChatMemberStatus.ADMINISTRATOR
            and st.status != enums.ChatMemberStatus.OWNER
            and str(userid) not in ADMINS
    ):
        return

    if len(message.command) < 2:
        return await sts.edit("No Input!!")
    template = message.text.split(" ", 1)[1]
    await save_group_settings(grp_id, 'template', template)
    await sts.edit(f"Successfully changed template for {title} to\n\n{template}")
