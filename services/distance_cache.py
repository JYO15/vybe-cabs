"""
Distance Cache — SQLite-based persistent cache for road distances and durations.

Rules:
- Cache results for 24 hours
- Round coordinates to 4 decimal places (~11m precision) as cache key
- Query cache before any external API call
- Works completely offline once populated

Schema:
  origin_lat, origin_lng, dest_lat, dest_lng → distance_m, duration_min, source, created_at
"""
import sqlite3, os, time, math, logging
from typing import Optional, Tuple

logger = logging.getLogger(__name__)

CACHE_DB   = os.path.join(os.path.dirname(__file__), "..", "data", "distance_cache.db")
CACHE_TTL  = 86400   # 24 hours in seconds
PRECISION  = 4       # decimal places for coordinate rounding (~11m)


def _conn():
    os.makedirs(os.path.dirname(CACHE_DB), exist_ok=True)
    c = sqlite3.connect(CACHE_DB, check_same_thread=False)
    c.execute("""
        CREATE TABLE IF NOT EXISTS distance_cache (
            origin_lat   REAL,
            origin_lng   REAL,
            dest_lat     REAL,
            dest_lng     REAL,
            distance_m   REAL,
            duration_min REAL,
            source       TEXT,
            created_at   REAL,
            PRIMARY KEY (origin_lat, origin_lng, dest_lat, dest_lng)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_created ON distance_cache(created_at)")
    c.commit()
    return c


def _key(lat1, lng1, lat2, lng2):
    return (round(lat1, PRECISION), round(lng1, PRECISION),
            round(lat2, PRECISION), round(lng2, PRECISION))


def get(lat1: float, lng1: float, lat2: float, lng2: float
        ) -> Optional[Tuple[float, float, str]]:
    """Returns (distance_m, duration_min, source) or None on miss."""
    try:
        k = _key(lat1, lng1, lat2, lng2)
        c = _conn()
        row = c.execute(
            "SELECT distance_m, duration_min, source, created_at FROM distance_cache "
            "WHERE origin_lat=? AND origin_lng=? AND dest_lat=? AND dest_lng=?", k
        ).fetchone()
        c.close()
        if row and (time.time() - row[3]) < CACHE_TTL:
            return row[0], row[1], row[2]
    except Exception as e:
        logger.warning("Cache get failed: %s", e)
    return None


def put(lat1: float, lng1: float, lat2: float, lng2: float,
        distance_m: float, duration_min: float, source: str = "osrm"):
    """Store a distance result in cache."""
    try:
        k = _key(lat1, lng1, lat2, lng2)
        c = _conn()
        c.execute(
            "INSERT OR REPLACE INTO distance_cache "
            "(origin_lat, origin_lng, dest_lat, dest_lng, distance_m, duration_min, source, created_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (*k, distance_m, duration_min, source, time.time())
        )
        c.commit()
        c.close()
    except Exception as e:
        logger.warning("Cache put failed: %s", e)


def stats() -> dict:
    """Cache statistics."""
    try:
        c = _conn()
        total   = c.execute("SELECT COUNT(*) FROM distance_cache").fetchone()[0]
        fresh   = c.execute("SELECT COUNT(*) FROM distance_cache WHERE created_at > ?",
                            (time.time() - CACHE_TTL,)).fetchone()[0]
        sources = c.execute("SELECT source, COUNT(*) FROM distance_cache GROUP BY source").fetchall()
        c.close()
        return {"total_entries": total, "fresh_entries": fresh, "stale_entries": total - fresh,
                "by_source": dict(sources)}
    except Exception as e:
        return {"error": str(e)}


def clear_stale():
    """Remove entries older than TTL."""
    try:
        c = _conn()
        deleted = c.execute("DELETE FROM distance_cache WHERE created_at < ?",
                            (time.time() - CACHE_TTL,)).rowcount
        c.commit()
        c.close()
        logger.info("Cache: cleared %d stale entries", deleted)
        return deleted
    except Exception as e:
        logger.warning("Cache clear failed: %s", e)
        return 0
