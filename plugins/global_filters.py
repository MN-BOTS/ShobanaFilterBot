"""Bot-admin commands for manual filters shared across chats."""

from html import unescape
import io

from pyrogram import Client, enums, filters

from database.global_filters import delete_global_filter, get_global_filters, save_global_filter
from info import ADMINS
from utils import get_file_id, parser, split_quotes

async def _identified_sender(_, __, message):
    return message.sender_chat is None


_MANAGE = (filters.private | filters.group) & filters.incoming & filters.user(ADMINS) & filters.create(_identified_sender)
_PLAIN = enums.ParseMode.DISABLED


@Client.on_message(filters.command('gfilter') & _MANAGE)
async def add_global_filter(client, message):
    args = message.text.split(None, 1)
    raw = split_quotes(args[1]) if len(args) > 1 else []
    if not raw or not raw[0].strip() or len(raw[0].strip()) > 128:
        return await message.reply_text(
            'Use /gfilter keyword reply, /gfilter "multiple words" reply, or reply to a message with /gfilter keyword. '
            'Triggers must be 1–128 characters.', parse_mode=_PLAIN,
        )
    key = raw[0].strip().lower()
    source = message.reply_to_message
    file = get_file_id(source) if source else None
    # Parse HTML from Telegram so entities (bold, links, etc.) survive saving.
    html_args = message.text.html.split(None, 1)
    body = split_quotes(html_args[1]) if len(html_args) > 1 else []
    content = body[1] if len(body) > 1 else ''
    if source and (source.caption or source.text):
        content = (source.caption or source.text).html
    reply, buttons, alerts = parser(content, key, alert_prefix='galert')
    alerts = [unescape(a).replace("\\n", "\n").replace("\\t", "\t") for a in alerts]
    if not reply.strip() and not file:
        return await message.reply_text('Add reply text or reply to a supported media message.', parse_mode=_PLAIN)

    # Existing URL buttons can be copied, but another bot's callback buttons
    # cannot be reused in a different chat. Our own alert buttons are scoped.
    rows = [[{'text': b.text, **({'url': unescape(b.url)} if b.url else {'callback_data': b.callback_data})}
             for b in row] for row in buttons]
    if source and source.reply_markup:
        for row in getattr(source.reply_markup, 'inline_keyboard', ()):
            urls = [{'text': b.text, 'url': b.url} for b in row if b.url]
            if urls:
                rows.append(urls)
    if any(len(b.get('callback_data', '').encode('utf-8')) > 64 for row in rows for b in row):
        return await message.reply_text('Use a shorter trigger for a filter with alert buttons.', parse_mode=_PLAIN)
    if any(len(alert) > 200 for alert in alerts):
        return await message.reply_text('Alert text must be at most 200 characters.', parse_mode=_PLAIN)

    await save_global_filter(key, reply, rows, file.file_id if file else None, alerts)
    await message.reply_text(f'Global filter saved: {key}', parse_mode=_PLAIN)


@Client.on_message(filters.command('gfilters') & _MANAGE)
async def list_global_filters(client, message):
    rules, _ = await get_global_filters()
    listing = '\n'.join(sorted(rules))
    if not listing:
        return await message.reply_text('No global filters are configured.', parse_mode=_PLAIN)
    result = f'Global filters ({len(rules)}):\n{listing}'
    if len(result.encode('utf-16-le')) > 8000:
        with io.BytesIO(result.encode('utf-8')) as document:
            document.name = 'global-filters.txt'
            return await message.reply_document(document)
    await message.reply_text(result, parse_mode=_PLAIN)


@Client.on_message(filters.command('delgfilter') & _MANAGE)
async def remove_global_filter(client, message):
    args = message.text.split(None, 1)
    if len(args) < 2:
        return await message.reply_text('Use /delgfilter followed by the trigger.', parse_mode=_PLAIN)
    key = args[1].strip().lower()
    if key.startswith(('"', "'", '“')):
        parts = split_quotes(key)
        if len(parts) == 1:
            key = parts[0]
    removed = await delete_global_filter(key)
    await message.reply_text(f'Global filter removed: {key}' if removed else 'Global filter not found.', parse_mode=_PLAIN)
