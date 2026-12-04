#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot

"""IMDb metadata access for the bot, powered by the ``ayyo-db`` package.

Everything goes through ``ayyo_db`` (https://ayyo-db-docs.pages.dev/) instead of
the old public HTTP wrapper. The package is a zero-dependency IMDb client that
uses its compiled Rust core when one is available, so lookups are fast and do
not depend on a third-party endpoint.

Package API (ayyo-db 3.x)::

    import ayyo_db

    results = ayyo_db.search("inception", page=1, per_page=5)   # SearchResponse
    movie = ayyo_db.get_title("tt1375666")                      # TitleDetail

    # or keep a client around / choose a timeout + cache TTL
    with ayyo_db.AyyoDb(timeout=10, cache_ttl=300) as client:
        results = client.search("kgf", page=1, per_page=5)
        detail = client.get_title("tt10698680")

Results are dicts with the canonical IMDb key names (``Title``, ``imdbID``,
``imdbRating``, ``nextPage``, ...). They are normalised here to the shapes the
plugins already consume, so handlers did not need to change:

    search_titles()  -> {"results": [...], "page": int, "next_page": int|None,
                         "total_results": int}
    title_details()  -> {"Title": ..., "Year": ..., "imdbID": ..., ...}

A legacy HTTP endpoint remains as an opt-out-able safety net for deployments
where the package is not installed yet (``IMDB_HTTP_FALLBACK=false`` disables it).
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import requests

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

AYYO_PER_PAGE = 10
HTTP_TIMEOUT = 10
MAX_QUERY_LENGTH = 200

IMDB_HTTP_FALLBACK = os.environ.get("IMDB_HTTP_FALLBACK", "True").strip().lower() in (
    "true",
    "1",
    "yes",
    "y",
    "on",
)
IMDB_API_BASE = os.environ.get("IMDB_API_BASE", "https://mn-api-imdb.vercel.app/api/search")

NA = "N/A"

_ayyo_module: Any = None
_ayyo_client: Any = None
_ayyo_checked = False


class IMDBClientError(RuntimeError):
    """Raised when neither ayyodb nor the fallback endpoint can answer."""


# --------------------------------------------------------------------------- #
# ayyodb loading
# --------------------------------------------------------------------------- #
def _load_ayyo_db() -> Optional[Any]:
    """Import ``ayyo_db`` once; return the module (or ``None`` if unavailable)."""
    global _ayyo_module, _ayyo_checked
    if _ayyo_checked:
        return _ayyo_module
    _ayyo_checked = True
    try:
        import ayyo_db  # noqa: WPS433  (distribution: ayyo-db)
    except Exception as exc:  # ImportError, or OSError from a broken native lib
        logger.warning(
            "ayyo-db is not available (%s). IMDb lookups will use the fallback "
            "endpoint; install it with "
            "`pip install --extra-index-url https://ayyo-db-docs.pages.dev/simple ayyo-db`.",
            exc,
        )
        return None
    _ayyo_module = ayyo_db
    return _ayyo_module


def _ayyo_client_instance(module: Any) -> Optional[Any]:
    """Build (once) a reusable client when the package exposes one."""
    global _ayyo_client
    if _ayyo_client is not None:
        return _ayyo_client
    client_cls = getattr(module, "AyyoDb", None) or getattr(module, "Client", None)
    if client_cls is None:
        return None
    try:
        _ayyo_client = client_cls()
    except Exception:
        logger.exception("Could not create an ayyo_db client; using module helpers")
        return None
    return _ayyo_client


def _reset_ayyo_cache() -> None:
    """Forget the cached import/client (used by tests)."""
    global _ayyo_module, _ayyo_client, _ayyo_checked
    _ayyo_module = None
    _ayyo_client = None
    _ayyo_checked = False


def _invoke(func, *args, **variants):
    """Call ``func`` with the documented keyword arguments, then older shapes.

    ayyo-db 3.x takes ``search(query, *, page=..., per_page=...)``. Earlier or
    repackaged builds may name the last argument ``limit`` or expect it
    positionally, so a ``TypeError`` about arguments falls through to those.
    """
    names = set(variants)
    attempts = [(args, dict(variants))]
    if "per_page" in names:
        attempts.append(
            (args, {"page": variants["page"], "limit": variants["per_page"]})
        )
        attempts.append((args + (variants["page"], variants["per_page"]), {}))

    last_error: Optional[TypeError] = None
    for call_args, call_kwargs in attempts:
        try:
            return func(*call_args, **call_kwargs)
        except TypeError as exc:
            message = str(exc)
            if "argument" not in message:
                raise
            last_error = exc
    raise last_error or IMDBClientError(f"{func!r} has an unsupported signature")


def _ayyo_search(query: str, page: int, per_page: int) -> Optional[Any]:
    """Run an ayyodb search, or return ``None`` when the package is unavailable."""
    module = _load_ayyo_db()
    if module is None:
        return None

    func = getattr(module, "search", None)
    if callable(func):
        return _invoke(func, query, page=page, per_page=per_page)

    client = _ayyo_client_instance(module)
    if client is not None and callable(getattr(client, "search", None)):
        return _invoke(client.search, query, page=page, per_page=per_page)
    return None


def _ayyo_title(imdb_id: str) -> Optional[Any]:
    """Fetch a title through ayyodb, or return ``None`` when unavailable."""
    module = _load_ayyo_db()
    if module is None:
        return None

    func = getattr(module, "get_title", None) or getattr(module, "getTitle", None)
    if callable(func):
        return _invoke(func, imdb_id)

    client = _ayyo_client_instance(module)
    if client is not None:
        func = getattr(client, "get_title", None) or getattr(client, "getTitle", None)
        if callable(func):
            return _invoke(func, imdb_id)
    return None


# --------------------------------------------------------------------------- #
# Normalisation helpers
# --------------------------------------------------------------------------- #
def _field(obj: Any, *names: str, default: Any = NA) -> Any:
    """Read the first present field from a dict or an object."""
    for name in names:
        if isinstance(obj, dict):
            if name in obj and obj[name] is not None:
                return obj[name]
        else:
            value = getattr(obj, name, None)
            if value is not None:
                return value
    return default


def _text(value: Any, default: str = NA) -> str:
    """Stringify a field, unwrapping enum-ish values and blank strings."""
    if value is None:
        return default
    value = getattr(value, "value", value)
    text = str(value).strip()
    return text or default


def _as_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _normalize_item(item: Any) -> Dict[str, str]:
    return {
        "Title": _text(_field(item, "Title", "title")),
        "Year": _text(_field(item, "Year", "year")),
        "imdbID": _text(_field(item, "imdbID", "imdb_id", "imdbid", "id")),
        "Type": _text(_field(item, "Type", "type", "kind"), default="movie"),
        "Poster": _text(_field(item, "Poster", "poster"), default=""),
    }


def _normalize_search(raw: Any, page: int, per_page: int) -> Dict[str, Any]:
    items = _field(raw, "Search", "search", "results", default=[]) or []
    if isinstance(items, dict):  # be forgiving about single-item payloads
        items = [items]
    results = [_normalize_item(item) for item in items]

    total = _as_int(_field(raw, "totalResults", "total_results", "total", default=0)) or 0
    next_page = _as_int(_field(raw, "nextPage", "next_page", default=None))
    if next_page is None and results:
        if total and page * per_page < total:
            next_page = page + 1
        elif not total and len(results) >= per_page:
            next_page = page + 1

    return {
        "results": results,
        "page": _as_int(_field(raw, "page", default=page)) or page,
        "next_page": next_page,
        "total_results": total,
    }


_TITLE_FIELDS = {
    "Title": ("Title", "title"),
    "Year": ("Year", "year"),
    "imdbID": ("imdbID", "imdb_id", "imdbid"),
    "Type": ("Type", "type", "kind"),
    "imdbRating": ("imdbRating", "imdb_rating", "rating"),
    "Runtime": ("Runtime", "runtime"),
    "Genres": ("Genres", "genres", "genre"),
    "Director": ("Director", "director"),
    "Writer": ("Writer", "writer"),
    "Stars": ("Stars", "stars", "cast"),
    "Language": ("Language", "language", "languages"),
    "ReleaseDate": ("ReleaseDate", "release_date", "released"),
    "Plot": ("Plot", "plot"),
    "Poster": ("Poster", "poster"),
}


def _normalize_title(raw: Any, imdb_id: str = "") -> Dict[str, Any]:
    detail: Dict[str, Any] = {}
    for target, aliases in _TITLE_FIELDS.items():
        value = _field(raw, *aliases)
        if target == "imdbID" and value == NA:
            value = imdb_id or NA
        if target == "Poster":
            # ayyodb reports a missing poster as "N/A"; the plugin checks for a
            # falsy value before sending a photo, so keep that contract.
            detail[target] = None if value in (NA, "") else _text(value, default="")
        else:
            detail[target] = _text(value)
    return detail


def _match_key(text: Any) -> str:
    """Lowercase and reduce a title to comparable alphanumeric words."""
    cleaned = "".join(ch if ch.isalnum() else " " for ch in str(text or "").lower())
    return " ".join(cleaned.split())


def _title_score(query_key: str, query_tokens: set, candidate: Any, year: Any) -> float:
    candidate_key = _match_key(_field(candidate, "Title", "title", default=""))
    if not query_key or not candidate_key:
        return 0.0
    if candidate_key == query_key:
        score = 1.0
    elif candidate_key.startswith(query_key) or query_key.startswith(candidate_key):
        score = 0.9
    elif query_key in candidate_key or candidate_key in query_key:
        score = 0.8
    else:
        candidate_tokens = set(candidate_key.split())
        score = 0.7 * (len(query_tokens & candidate_tokens) / max(len(query_tokens), 1))
    candidate_year = _field(candidate, "Year", "year", default="")
    if year and candidate_year and str(year) == str(candidate_year):
        score += 0.05
    return score


def best_match(results: List[Dict[str, Any]], query: str, year: Any = None) -> Optional[Dict[str, Any]]:
    """Return the result whose title best matches ``query``.

    Search sources rank by their own popularity/relevance signal, which can put
    an unrelated title first (e.g. "Blood Legacy" -> "Plains: Testimony of an
    Ethnocide"). The first result still wins whenever nothing scores higher, so
    behaviour only changes when a clearly better title is present.
    """
    if not results:
        return None
    query_key = _match_key(query)
    query_tokens = set(query_key.split())
    best = results[0]
    best_score = -1.0
    for item in results:
        score = _title_score(query_key, query_tokens, item, year)
        if score > best_score + 1e-9:
            best, best_score = item, score
    return best


# --------------------------------------------------------------------------- #
# Fallback HTTP endpoint (only when ayyodb cannot answer)
# --------------------------------------------------------------------------- #
def _http_json(url: str) -> Dict[str, Any]:
    response = requests.get(url, timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    return response.json()


def _require_fallback() -> None:
    if not IMDB_HTTP_FALLBACK:
        raise IMDBClientError(
            "ayyo-db is unavailable and IMDB_HTTP_FALLBACK is disabled; install it "
            "with `pip install --extra-index-url https://ayyo-db-docs.pages.dev/simple ayyo-db`."
        )


def _http_search(query: str, page: int) -> Dict[str, Any]:
    _require_fallback()
    logger.info("Falling back to %s for IMDb search", IMDB_API_BASE)
    payload = _http_json(f"{IMDB_API_BASE}?q={quote_plus(query)}&page={page}")
    return _normalize_search(payload, page, AYYO_PER_PAGE)


def _http_title(imdb_id: str) -> Dict[str, Any]:
    _require_fallback()
    logger.info("Falling back to %s for IMDb title %s", IMDB_API_BASE, imdb_id)
    payload = _http_json(f"{IMDB_API_BASE}?id={quote_plus(imdb_id)}")
    return _normalize_title(payload, imdb_id)


# --------------------------------------------------------------------------- #
# Public (synchronous) API — call through the async wrappers from handlers
# --------------------------------------------------------------------------- #
def search_titles(query: str, page: int = 1, per_page: int = AYYO_PER_PAGE) -> Dict[str, Any]:
    """Search IMDb through ayyodb and return the bot's normalised payload."""
    query = (query or "").strip()[:MAX_QUERY_LENGTH]
    page = max(1, _as_int(page) or 1)
    per_page = min(20, max(1, _as_int(per_page) or AYYO_PER_PAGE))
    if not query:
        return {"results": [], "page": page, "next_page": None, "total_results": 0}

    try:
        raw = _ayyo_search(query, page, per_page)
    except Exception as exc:
        logger.warning("ayyo-db search failed for %r (page %s): %s", query, page, exc)
        raw = None

    if raw is None:
        return _http_search(query, page)
    return _normalize_search(raw, page, per_page)


def title_details(imdb_id: str) -> Dict[str, Any]:
    """Fetch one title's metadata through ayyodb (``tt`` id required)."""
    imdb_id = str(imdb_id or "").strip()
    if not imdb_id:
        raise IMDBClientError("An IMDb title id such as tt1375666 is required")

    try:
        raw = _ayyo_title(imdb_id)
    except Exception as exc:
        logger.warning("ayyo-db get_title failed for %s: %s", imdb_id, exc)
        raw = None

    if raw is None:
        return _http_title(imdb_id)
    return _normalize_title(raw, imdb_id)


# --------------------------------------------------------------------------- #
# Async wrappers
# --------------------------------------------------------------------------- #
async def search_titles_async(query: str, page: int = 1, per_page: int = AYYO_PER_PAGE):
    return await asyncio.to_thread(search_titles, query, page, per_page)


async def title_details_async(imdb_id: str):
    return await asyncio.to_thread(title_details, imdb_id)
