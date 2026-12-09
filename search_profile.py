#  @MrMNTG @MusammilN
#please give credits https://github.com/MN-BOTS/ShobanaFilterBot

"""Owner/admin-only search timing.

Only searches made by the ids in ``ADMINS`` are profiled. For anyone else the
callers pass ``stats=None``, which makes every hook here a no-op — no dict
allocation, no timing, no logging.

Example line produced for an admin::

    Search profile (admin 123): q='kgf 2' results=10 handler=143ms db=118.4ms
    backend=mongo cache=miss filter=1.2ms rust=0.3ms text=0.0ms mongo=110.5ms
    atlas=0.0ms sql=0.0ms
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Iterable, Optional

search_logger = logging.getLogger("search_profile")

_admin_ids = frozenset()


def configure(admin_ids: Iterable[Any]) -> None:
    """Register the owner/admin ids allowed to trigger profiling."""
    global _admin_ids
    _admin_ids = frozenset(admin_ids)


def is_admin(user: Any) -> bool:
    """True only for an owner/admin listed in ``ADMINS``."""
    user_id = getattr(user, "id", None)
    return user_id is not None and user_id in _admin_ids


def start() -> float:
    """Start a span; cheap enough to call unconditionally."""
    return time.perf_counter()


def elapsed_ms(started_at: float) -> float:
    """Milliseconds since ``start()``, rounded for the log/summary."""
    return round((time.perf_counter() - started_at) * 1000, 1)


def log(
    user: Any,
    query: str,
    stats: Optional[Dict[str, Any]],
    started_at: float,
    result_count: int,
) -> None:
    """Log one timing line for an admin search; silently skip everyone else."""
    if stats is None:
        return
    search_logger.info(
        "Search profile (admin %s): q=%r results=%s handler=%.0fms db=%.1fms "
        "backend=%s cache=%s filter=%.1fms rust=%.1fms text=%.1fms mongo=%.1fms "
        "atlas=%.1fms sql=%.1fms",
        getattr(user, "id", None),
        query,
        result_count,
        (time.perf_counter() - started_at) * 1000,
        stats.get("db_ms", 0.0),
        stats.get("backend", "unknown"),
        stats.get("cache", "unknown"),
        stats.get("filter_ms", 0.0),
        stats.get("rust_ms", 0.0),
        stats.get("text_ms", 0.0),
        stats.get("mongo_ms", 0.0),
        stats.get("atlas_ms", 0.0),
        stats.get("sql_ms", 0.0),
    )


def summary(stats: Optional[Dict[str, Any]], started_at: Optional[float] = None) -> str:
    """One-line plain-text summary for the admin's chat (empty for everyone else).

    Zero-valued stages are dropped so the line stays short, e.g.::

        ⚡ Search: handler 440ms · db 439.9ms · backend mongo · cache miss · mongo 439.9ms
    """
    if stats is None:
        return ""
    parts = []
    if started_at is not None:
        parts.append(f"handler {(time.perf_counter() - started_at) * 1000:.0f}ms")
    parts.append(f"db {stats.get('db_ms', 0.0):.1f}ms")
    parts.append(f"backend {stats.get('backend', 'unknown')}")
    parts.append(f"cache {stats.get('cache', 'unknown')}")
    for stage in ("filter", "rust", "text", "mongo", "atlas", "sql", "imdb"):
        value = stats.get(f"{stage}_ms") or 0.0
        if value:
            parts.append(f"{stage} {value:.1f}ms")
    return "⚡ Search: " + " · ".join(parts)
