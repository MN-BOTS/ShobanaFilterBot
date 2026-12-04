import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# info.py reads these at import time; keep the test hermetic.
os.environ.setdefault('API_ID', '12345')
os.environ.setdefault('API_HASH', '0123456789abcdef0123456789abcdef')
os.environ.setdefault('DATABASE_URI', 'mongodb://127.0.0.1:27017/?connect=false')
os.environ['IMDB_TEMPLATE'] = '<b>{title}</b> ({year}) [{kind}] {imdb_id} {rating}'

from plugins import misc  # noqa: E402  (import after the environment is set)


IMDB = {
    'title': 'Inception',
    'votes': 'N/A',
    'aka': 'N/A',
    'seasons': 'N/A',
    'box_office': 'N/A',
    'localized_title': 'Inception',
    'kind': 'movie',
    'imdb_id': 'tt1375666',
    'cast': 'Leonardo DiCaprio',
    'runtime': '2h 28m',
    'countries': 'N/A',
    'certificates': 'N/A',
    'languages': 'English',
    'director': 'Christopher Nolan',
    'writer': 'Christopher Nolan',
    'producer': 'N/A',
    'composer': 'N/A',
    'cinematographer': 'N/A',
    'music_team': 'N/A',
    'distributors': 'N/A',
    'release_date': '2010-07-16',
    'year': '2010',
    'genres': 'Action, Adventure, Sci-Fi',
    'poster': None,
    'plot': 'A thief who steals corporate secrets.',
    'rating': '8.8',
    'url': 'https://www.imdb.com/title/tt1375666',
}


def _callback(data):
    message = MagicMock()
    message.reply_to_message = None
    message.edit = AsyncMock()
    message.reply = AsyncMock()
    message.reply_photo = AsyncMock()
    message.delete = AsyncMock()
    query = MagicMock()
    query.data = data
    query.message = message
    query.answer = AsyncMock()
    return query


class ImdbCallbackCaptionTest(unittest.IsolatedAsyncioTestCase):
    async def test_template_with_kind_renders(self):
        """**locals() used to collide with the explicit kind= field, raising TypeError."""
        query = _callback('imdb#tt1375666#movie')
        with patch.object(misc, 'get_poster', AsyncMock(return_value=dict(IMDB))):
            await misc.imdb_callback(None, query)

        query.answer.assert_awaited_once()
        caption = query.message.edit.call_args.args[0]
        self.assertIn('<b>Inception</b>', caption)
        self.assertIn('[movie]', caption)
        self.assertIn('tt1375666', caption)

    async def test_two_part_callback_data_from_old_buttons(self):
        """Buttons sent before the kind suffix existed must keep working."""
        query = _callback('imdb#tt1375666')
        get_poster = AsyncMock(return_value=dict(IMDB))
        with patch.object(misc, 'get_poster', get_poster):
            await misc.imdb_callback(None, query)

        self.assertEqual(get_poster.await_args.kwargs, {'query': 'tt1375666', 'id': True, 'kind': None})
        query.message.edit.assert_awaited_once()

    async def test_kind_suffix_is_forwarded_to_poster(self):
        query = _callback('imdb#tt0903747#series')
        get_poster = AsyncMock(return_value=dict(IMDB))
        with patch.object(misc, 'get_poster', get_poster):
            await misc.imdb_callback(None, query)

        self.assertEqual(get_poster.await_args.kwargs['kind'], 'series')


if __name__ == '__main__':
    unittest.main()
