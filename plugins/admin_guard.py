"""Make an admin command say what went wrong instead of going quiet.

An exception inside a handler only reaches the log, so a command that fails looks
like a command that was never answered. Wrapping the handler logs the traceback and
answers the admin with the error, on the same screen it was asked from.
"""

import logging
from functools import wraps

logger = logging.getLogger(__name__)


def reports_errors(name):
    """Log the traceback and tell the admin what the command died of."""
    def decorator(handler):
        @wraps(handler)
        async def wrapper(client, update):
            try:
                return await handler(client, update)
            except Exception as exc:
                logger.exception('%s failed', name)
                text = f'❌ {name} failed: {type(exc).__name__}: {str(exc)[:200]}'
                try:
                    if getattr(update, 'data', None) is not None:
                        await update.answer(text[:190], show_alert=True)
                    else:
                        await update.reply_text(text, quote=True)
                except Exception:
                    logger.exception('%s: could not report the error', name)
                return None
        return wrapper
    return decorator
