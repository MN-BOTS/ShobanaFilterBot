"""Rotating force-subscribe commands and catalog file prompts."""

import re
import logging

from pyrogram import Client, enums, filters
from pyrogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from info import ADMINS, RANDOM_FSUB
from random_fsub import rotation
from utils import create_invite_links, get_fixed_fsub_channels, get_or_create_invite_link, is_subscribed, temp, styled_button

logger = logging.getLogger(__name__)
HELP = (
    '/randomfsub status\n/randomfsub fixed -100123… (or fixed legacy)\n'
    '/randomfsub add -100456… [10k]  (limit optional; blank = unlimited)\n'
    '/randomfsub limit -100456… [15000]  (blank = unlimited)\n'
    '/randomfsub remove -100456…'
)


def _limit(value):
    if not re.fullmatch(r'[0-9]{1,9}k?', value):
        raise ValueError('Use a positive request limit, for example 10000 or 10k.')
    count = int(value.rstrip('k')) * (1000 if value.endswith('k') else 1)
    if not 0 < count <= 1_000_000_000:
        raise ValueError('The request limit must be between 1 and 1,000,000,000.')
    return count


@Client.on_message(filters.command('randomfsub') & filters.private & filters.incoming & filters.user(ADMINS))
async def manage_rotation(client, message):
    if not RANDOM_FSUB:
        return await message.reply_text('Set RANDOM_FSUB=true and restart to enable rotating force-subscribe.')
    args = message.text.lower().split()[1:]
    action = args[0] if args else 'status'
    if action == 'status' and len(args) <= 1:
        cfg, counts = await rotation.config()
        fixed = await get_fixed_fsub_channels()
        lines = [f"Fixed FSUB: {cfg['fixed'] if cfg['fixed'] is not None else 'legacy /fsub channels'}"]
        for cid, item in cfg['pool'].items():
            count = counts[int(cid)]
            limit = item.get('limit')
            limit_text = 'unlimited' if limit is None else str(limit)
            state = 'fixed, not rotating' if int(cid) in fixed else (
                'retired' if limit is not None and count >= limit else 'active')
            lines.append(f"{cid}: {count}/{limit_text} ({state})")
        return await message.reply_text('\n'.join(lines) + '\n\n' + HELP, parse_mode=enums.ParseMode.DISABLED)
    if action == 'fixed' and args[1:] == ['legacy']:
        await rotation.change('fixed')
        return await message.reply_text('Using the legacy /fsub channels as fixed requirements.')
    if action not in {'fixed', 'add', 'limit', 'remove'}:
        return await message.reply_text(HELP, parse_mode=enums.ParseMode.DISABLED)
    # The request limit is optional for add/limit: omitting it means unlimited.
    if action in {'fixed', 'remove'} and len(args) != 2:
        return await message.reply_text(HELP, parse_mode=enums.ParseMode.DISABLED)
    if action in {'add', 'limit'} and len(args) not in (2, 3):
        return await message.reply_text(HELP, parse_mode=enums.ParseMode.DISABLED)
    try:
        if not re.fullmatch(r'-100[0-9]{1,16}', args[1]):
            raise ValueError('Use a numeric Telegram channel/supergroup ID starting with -100.')
        channel = int(args[1])
        limit = _limit(args[2]) if len(args) == 3 else None
        link = None
        if action == 'add':
            if channel in await get_fixed_fsub_channels():
                raise ValueError('A fixed channel cannot also be in rotation.')
            link = await get_or_create_invite_link(client, channel, 'random_fsub:request',
                                                    creates_join_request=True, name='Rotating FSUB')
            if not link:
                raise ValueError('Could not create the request link. Give the bot invite permissions in that chat.')
        elif action == 'fixed':
            try:
                await client.get_chat(channel)
            except Exception as exc:
                raise ValueError('Make sure the bot has access to the fixed channel first.') from exc
        await rotation.change(action, channel, limit, link)
    except ValueError as exc:
        return await message.reply_text(str(exc), parse_mode=enums.ParseMode.DISABLED)
    await message.reply_text(f'Updated rotating FSUB: {action} {channel}. Use /randomfsub status to review.')


async def file_requirements(client, user_id, file_id):
    """Return markup for unsatisfied requirements, or None if delivery may proceed."""
    fixed = await get_fixed_fsub_channels()
    fixed_ok = await is_subscribed(user_id, client, channels=fixed)
    challenge = await rotation.challenge(user_id, file_id, fixed_ok=fixed_ok, fixed_channels=fixed)
    if challenge:
        cid, _ = challenge
        try:
            member = await client.get_chat_member(cid, user_id)
            already_member = member.status in (enums.ChatMemberStatus.MEMBER,
                                               enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)
        except Exception:
            already_member = False
        if already_member:
            challenge = await rotation.challenge(user_id, file_id, fixed_ok=fixed_ok, fixed_channels=fixed, member=cid)
    if fixed_ok and not challenge:
        return None
    links = await create_invite_links(client, channels=fixed) if not fixed_ok else {}
    buttons = [[styled_button('📩 Request to Join', url=url, style='success')] for url in links.values()]
    if challenge:
        buttons.append([styled_button('📩 Request to Join', url=challenge[1], style='success')])
    return buttons


def retry_file_button(file_id, protected, payload=None):
    prefix = 'checksubp' if protected else 'checksub'
    callback = f'{prefix}#{file_id}'
    if len(callback.encode()) <= 64 and payload is None:
        return styled_button('🔄 Try Again', callback_data=callback, style='primary')
    payload = payload or f"{'filep' if protected else 'file'}_{file_id}"
    return styled_button('🔄 Try Again', url=f'https://t.me/{temp.U_NAME}?start={payload}', style='primary')
