import sys
import types
import unittest
from unittest.mock import MagicMock, patch

import imdb_client


class FakeItem:
    """Attribute-style result, as a stricter binding might return it."""

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


SEARCH_PAYLOAD = {
    "Search": [
        {
            "Title": "Inception",
            "Year": "2010",
            "imdbID": "tt1375666",
            "Type": "movie",
            "Poster": "https://m.media-amazon.com/inception.jpg",
        }
    ],
    "totalResults": "42",
    "Response": "True",
    "page": 2,
    "nextPage": 3,
}

TITLE_PAYLOAD = {
    "Title": "Inception",
    "Year": "2010",
    "imdbID": "tt1375666",
    "Type": "movie",
    "imdbRating": "8.8",
    "Runtime": "2h 28m",
    "Genres": "Action, Adventure, Sci-Fi",
    "Director": "Christopher Nolan",
    "Writer": "Christopher Nolan",
    "Stars": "Leonardo DiCaprio",
    "Language": "English",
    "ReleaseDate": "2010-07-16",
    "Plot": "A thief who steals corporate secrets.",
    "Poster": "https://m.media-amazon.com/inception.jpg",
}


def _install_module(**attributes):
    module = types.ModuleType("ayyo_db")
    for name, value in attributes.items():
        setattr(module, name, value)
    sys.modules["ayyo_db"] = module
    return module


class AyyodbSearchTest(unittest.TestCase):
    def setUp(self):
        imdb_client._reset_ayyo_cache()
        self.addCleanup(imdb_client._reset_ayyo_cache)
        self.addCleanup(sys.modules.pop, "ayyo_db", None)

    def test_search_uses_module_helper_and_normalises_payload(self):
        calls = {}

        def search(query, *, page=1, per_page=10):
            calls.update(query=query, page=page, per_page=per_page)
            return dict(SEARCH_PAYLOAD, page=page)

        _install_module(search=search)
        with patch.object(imdb_client.requests, "get") as http_get:
            data = imdb_client.search_titles("inception", page=2)

        http_get.assert_not_called()
        self.assertEqual(calls, {"query": "inception", "page": 2, "per_page": 10})
        self.assertEqual(data["page"], 2)
        self.assertEqual(data["next_page"], 3)
        self.assertEqual(data["total_results"], 42)
        self.assertEqual(
            data["results"],
            [
                {
                    "Title": "Inception",
                    "Year": "2010",
                    "imdbID": "tt1375666",
                    "Type": "movie",
                    "Poster": "https://m.media-amazon.com/inception.jpg",
                }
            ],
        )

    def test_search_supports_client_class_and_attribute_results(self):
        class AyyoDb:
            def __init__(self, *args, **kwargs):
                self.kwargs = kwargs

            def search(self, query, *, page=1, per_page=10):
                return FakeItem(
                    Search=[
                        FakeItem(
                            Title="K.G.F: Chapter 2",
                            Year="2022",
                            imdbID="tt10698680",
                            Type="movie",
                            Poster="N/A",
                        )
                    ],
                    totalResults="1",
                    page=page,
                    nextPage=None,
                )

        _install_module(AyyoDb=AyyoDb)
        data = imdb_client.search_titles("kgf 2")

        self.assertEqual(data["results"][0]["Title"], "K.G.F: Chapter 2")
        self.assertEqual(data["results"][0]["imdbID"], "tt10698680")
        self.assertIsNone(data["next_page"])

    def test_search_tolerates_positional_only_binding(self):
        def search(query, page, limit):  # pragma: no cover - compatibility path
            return dict(SEARCH_PAYLOAD, page=page)

        _install_module(search=search)
        data = imdb_client.search_titles("inception", page=2)
        self.assertEqual(data["results"][0]["Title"], "Inception")

    def test_empty_query_short_circuits(self):
        _install_module(search=MagicMock(side_effect=AssertionError("must not be called")))
        self.assertEqual(imdb_client.search_titles("   ")["results"], [])

    def test_search_falls_back_to_http_when_package_missing(self):
        response = MagicMock()
        response.json.return_value = SEARCH_PAYLOAD
        with patch.object(imdb_client, "_ayyo_search", return_value=None), patch.object(
            imdb_client.requests, "get", return_value=response
        ) as http_get:
            data = imdb_client.search_titles("interstellar")

        http_get.assert_called_once()
        self.assertIn(imdb_client.IMDB_API_BASE, http_get.call_args.args[0])
        self.assertIn("q=interstellar", http_get.call_args.args[0])
        self.assertEqual(data["results"][0]["Title"], "Inception")

    def test_search_raises_when_package_missing_and_fallback_disabled(self):
        with patch.object(imdb_client, "_ayyo_search", return_value=None), patch.object(
            imdb_client, "IMDB_HTTP_FALLBACK", False
        ):
            with self.assertRaises(imdb_client.IMDBClientError):
                imdb_client.search_titles("inception")


class AyyodbTitleTest(unittest.TestCase):
    def setUp(self):
        imdb_client._reset_ayyo_cache()
        self.addCleanup(imdb_client._reset_ayyo_cache)
        self.addCleanup(sys.modules.pop, "ayyo_db", None)

    def test_get_title_normalises_payload(self):
        seen = {}
        _install_module(get_title=lambda imdb_id: seen.setdefault(imdb_id, TITLE_PAYLOAD))
        with patch.object(imdb_client.requests, "get") as http_get:
            detail = imdb_client.title_details("tt1375666")

        http_get.assert_not_called()
        self.assertIn("tt1375666", seen)
        self.assertEqual(detail["Title"], "Inception")
        self.assertEqual(detail["imdbRating"], "8.8")
        self.assertEqual(detail["imdbID"], "tt1375666")
        self.assertEqual(detail["Poster"], "https://m.media-amazon.com/inception.jpg")

    def test_get_title_maps_missing_poster_to_none(self):
        payload = dict(TITLE_PAYLOAD, Poster="N/A")
        _install_module(get_title=lambda imdb_id: payload)
        self.assertIsNone(imdb_client.title_details("tt1375666")["Poster"])

    def test_get_title_supports_snake_case_client(self):
        class AyyoDb:
            def get_title(self, imdb_id):
                return FakeItem(
                    title="Breaking Bad",
                    year="2008",
                    imdb_id=imdb_id,
                    type="series",
                    imdb_rating="9.5",
                    runtime="49m",
                    genres="Crime, Drama",
                    director="Vince Gilligan",
                    writer="Vince Gilligan",
                    stars="Bryan Cranston",
                    language="English",
                    release_date="2008-01-20",
                    plot="A chemistry teacher.",
                    poster=None,
                )

        _install_module(AyyoDb=AyyoDb)
        detail = imdb_client.title_details("tt0903747")
        self.assertEqual(detail["Title"], "Breaking Bad")
        self.assertEqual(detail["ReleaseDate"], "2008-01-20")
        self.assertEqual(detail["imdbID"], "tt0903747")
        self.assertIsNone(detail["Poster"])

    def test_get_title_requires_an_id(self):
        with self.assertRaises(imdb_client.IMDBClientError):
            imdb_client.title_details("   ")



class BestMatchTest(unittest.TestCase):
    """Search sources can rank an unrelated title first; the picker fixes that."""

    def test_exact_title_beats_junk_first_result(self):
        results = [
            {"Title": "Plains: Testimony of an Ethnocide", "Year": "1971", "imdbID": "tt0067549"},
            {"Title": "Blood Legacy", "Year": "2024", "imdbID": "tt32592867"},
        ]
        self.assertEqual(
            imdb_client.best_match(results, "blood legacy")["imdbID"],
            "tt32592867",
        )

    def test_first_result_kept_when_nothing_matches_better(self):
        results = [
            {"Title": "Sex o no sex", "Year": "2023", "imdbID": "tt1"},
            {"Title": "20 Dogs", "Year": "2021", "imdbID": "tt2"},
        ]
        self.assertEqual(imdb_client.best_match(results, "run away")["imdbID"], "tt1")

    def test_prefix_match_survives_extra_words(self):
        results = [
            {"Title": "Unrelated", "Year": "2001", "imdbID": "tt1"},
            {"Title": "Firefly Wedding: The Movie", "Year": "2025", "imdbID": "tt2"},
        ]
        self.assertEqual(
            imdb_client.best_match(results, "firefly wedding")["imdbID"],
            "tt2",
        )

    def test_year_breaks_ties_between_identical_titles(self):
        results = [
            {"Title": "Run Away", "Year": "2019", "imdbID": "tt1"},
            {"Title": "Run Away", "Year": "2026", "imdbID": "tt2"},
        ]
        self.assertEqual(imdb_client.best_match(results, "run away", "2026")["imdbID"], "tt2")

    def test_empty_results_return_none(self):
        self.assertIsNone(imdb_client.best_match([], "anything"))


if __name__ == "__main__":
    unittest.main()
