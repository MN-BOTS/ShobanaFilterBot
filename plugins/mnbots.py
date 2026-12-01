#  @MrMNTG @MusammilN
from pyrogram import Client
from pyrogram.types import ChatJoinRequest
from database.users_chats_db import db
from utils import JOIN_REQUEST_USERS, get_fixed_fsub_channels
from info import RANDOM_FSUB

@Client.on_chat_join_request()
async def join_request_handler(client, update: ChatJoinRequest):
    user_id = update.from_user.id
    chat_id = update.chat.id

    auth_channels = await get_fixed_fsub_channels()
    if RANDOM_FSUB and chat_id not in auth_channels:
        from random_fsub import rotation

        link = update.invite_link.invite_link if update.invite_link else None
        await rotation.record_join_request(user_id, chat_id, link, fixed_channels=auth_channels)
        return
    if chat_id in auth_channels:
        if user_id not in JOIN_REQUEST_USERS:
            JOIN_REQUEST_USERS[user_id] = set()
        JOIN_REQUEST_USERS[user_id].add(chat_id)
        await db.add_join_user(user_id, chat_id, update.from_user.first_name or "")

#  @MrMNTG @MusammilN
