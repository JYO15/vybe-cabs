"""
Distance Service v8 — 3-Layer Architecture
===========================================

Layer 1 — Haversine (local, zero API calls)
  Used for: clustering, nearest-neighbour search, dead km checks
  Speed: instant

Layer 2 — OSRM (free, real roads, no limits)
  Used for: route distance, trip duration, departure time calculation
  Speed: 50-200ms per call, cached after first call

Layer 3 — Google Maps (paid, real-time traffic)
  Used for: ONLY final ETA on committed trips (1 call per trip)
  NEVER used for bulk distance calculations
  Speed: 200-500ms, rate limited

Cache: SQLite, 24-hour TTL. All Layer 2+3 results cached.
Result: 90%+ reduction in Google Maps calls vs previous architecture.
"""
import os, math, logging
from typing import Optional, Tuple, List
from services.distance_cache import get as cache_get, put as cache_put, stats as cache_stats
from services.osrm import road_distance as osrm_distance, route_distance as osrm_route

logger = logging.getLogger(__name__)
GMAPS_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "")
_gmaps_calls = 0


# ── Layer 1: Haversine ────────────────────────────────────────────────────────
def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Straight-line distance in metres. Zero external calls. Use for clustering."""
    R = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl  = math.radians(lat2-lat1), math.radians(lon2-lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    return haversine(lat1, lon1, lat2, lon2) / 1000


# ── Layer 2: OSRM (cached) ────────────────────────────────────────────────────
def road_distance_m(lat1: float, lon1: float,
                    lat2: float, lng2: float) -> float:
    """
    Real road distance in metres via OSRM.
    Checks cache first. Falls back to Haversine×1.35 if OSRM unreachable.
    """
    cached = cache_get(lat1, lon1, lat2, lng2)
    if cached:
        return cached[0]

    dist_m, dur_min, source = osrm_distance(lat1, lon1, lat2, lng2)
    cache_put(lat1, lon1, lat2, lng2, dist_m, dur_min, source)
    return dist_m


def road_distance_km(lat1, lon1, lat2, lon2) -> float:
    return road_distance_m(lat1, lon1, lat2, lon2) / 1000


def travel_time_min(lat1: float, lon1: float,
                    lat2: float, lon2: float,
                    traffic_buffer: float = 0.20) -> float:
    """
    Travel time in minutes via OSRM + traffic buffer.
    Cached. No Google Maps used here.
    """
    cached = cache_get(lat1, lon1, lat2, lon2)
    if cached:
        return cached[1] * (1 + traffic_buffer)

    dist_m, dur_min, source = osrm_distance(lat1, lon1, lat2, lon2)
    cache_put(lat1, lon1, lat2, lon2, dist_m, dur_min, source)
    return dur_min * (1 + traffic_buffer)


def route_road_distance(stops: List[Tuple[float, float]],
                        office_lat: float, office_lng: float,
                        trip_type: str = "login") -> Tuple[float, float]:
    """
    Total road distance + duration for a multi-stop trip via OSRM.
    Returns (distance_m, duration_min).
    Each leg is individually cached.
    """
    if not stops:
        return 0.0, 0.0

    points = [(office_lat, office_lng)] + list(stops)
    if trip_type == "login":
        points.append((office_lat, office_lng))

    total_dist = 0.0
    total_dur  = 0.0

    for i in range(len(points) - 1):
        la1, lo1 = points[i]
        la2, lo2 = points[i+1]

        cached = cache_get(la1, lo1, la2, lo2)
        if cached:
            total_dist += cached[0]
            total_dur  += cached[1]
        else:
            from services.osrm import road_distance as od
            d, t, s = od(la1, lo1, la2, lo2)
            cache_put(la1, lo1, la2, lo2, d, t, s)
            total_dist += d
            total_dur  += t

    return total_dist, total_dur


# ── Layer 3: Google Maps — FINAL ETA ONLY ────────────────────────────────────
def gmaps_eta_minutes(origin_lat: float, origin_lng: float,
                       dest_lat: float, dest_lng: float) -> Optional[float]:
    """
    Google Maps with live traffic — called ONLY for committed trip ETA.
    One call per trip, never for bulk calculations.
    Returns duration in minutes with current traffic, or None if unavailable.
    """
    global _gmaps_calls
    if not GMAPS_KEY:
        return None

    # Check cache first (even Google results cached)
    cached = cache_get(origin_lat, origin_lng, dest_lat, dest_lng)
    if cached and cached[2] == "google":
        return cached[1]

    try:
        import requests, time
        r = requests.get(
            "https://maps.googleapis.com/maps/api/distancematrix/json",
            params={"origins": f"{origin_lat},{origin_lng}",
                    "destinations": f"{dest_lat},{dest_lng}",
                    "key": GMAPS_KEY, "mode": "driving",
                    "departure_time": "now"},
            timeout=8,
        )
        _gmaps_calls += 1
        if r.status_code == 200:
            data = r.json()
            if data.get("status") == "OK":
                el = data["rows"][0]["elements"][0]
                if el.get("status") == "OK":
                    dur = el.get("duration_in_traffic", el.get("duration", {}))
                    dur_min = float(dur.get("value", 0)) / 60
                    dist_m  = float(el["distance"]["value"])
                    cache_put(origin_lat, origin_lng, dest_lat, dest_lng,
                              dist_m, dur_min, "google")
                    logger.info("Google Maps ETA: %.1f min (call #%d)", dur_min, _gmaps_calls)
                    return dur_min
    except Exception as e:
        logger.warning("Google Maps ETA failed: %s", e)
    return None


# ── Status ────────────────────────────────────────────────────────────────────
def distance_system_status() -> dict:
    from services.osrm import server_status
    return {
        "architecture": "3-layer (Haversine → OSRM → Google Maps)",
        "google_maps_key": bool(GMAPS_KEY),
        "google_maps_calls_this_session": _gmaps_calls,
        "google_maps_role": "Final ETA only (1 call per committed trip)",
        "osrm_servers": server_status(),
        "cache": cache_stats(),
    }
