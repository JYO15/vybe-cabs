"""
OSRM Integration — Open Source Routing Machine
===============================================
Free, open source, real road distances with no API limits.

Endpoints used:
  Public demo : http://router.project-osrm.org   (testing only — no SLA)
  Self-hosted : http://localhost:5000             (production — Docker)

Fallback chain:
  Self-hosted OSRM → Public OSRM → Haversine × 1.35

OSRM API used:
  /route/v1/driving/{lng1},{lat1};{lng2},{lat2}
  Returns: distance (metres), duration (seconds)
"""
import math, logging, requests, os
from typing import Optional, Tuple, List

logger = logging.getLogger(__name__)

# ── Config ────────────────────────────────────────────────────────────────────
OSRM_LOCAL   = os.getenv("OSRM_URL",    "http://localhost:5000")
OSRM_PUBLIC  = "http://router.project-osrm.org"
OSRM_TIMEOUT = 5    # seconds — fast fail, fall back to Haversine
_available   = {}   # cache which servers are reachable


def _haversine(lat1, lon1, lat2, lon2) -> float:
    """Straight-line distance in metres."""
    R = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl  = math.radians(lat2-lat1), math.radians(lon2-lon1)
    a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))


def _call_osrm(base_url: str, lat1: float, lng1: float,
               lat2: float, lng2: float) -> Optional[Tuple[float, float]]:
    """Single OSRM route call. Returns (distance_m, duration_min) or None."""
    try:
        url = f"{base_url}/route/v1/driving/{lng1},{lat1};{lng2},{lat2}"
        r   = requests.get(url, params={"overview": "false"}, timeout=OSRM_TIMEOUT)
        if r.status_code == 200:
            data  = r.json()
            if data.get("code") == "Ok":
                route = data["routes"][0]
                return float(route["distance"]), float(route["duration"]) / 60
    except Exception as e:
        logger.debug("OSRM call failed (%s): %s", base_url, e)
    return None


def _call_osrm_table(base_url: str,
                     coords: List[Tuple[float, float]]) -> Optional[List[List[float]]]:
    """
    OSRM table (distance matrix) for multiple origins → same destinations.
    coords = [(lat, lng), ...] all used as both origins and destinations.
    Returns matrix[i][j] = distance_m from coords[i] to coords[j].
    """
    try:
        coord_str = ";".join(f"{lng},{lat}" for lat, lng in coords)
        url = f"{base_url}/table/v1/driving/{coord_str}"
        r   = requests.get(url, params={"annotations": "distance"}, timeout=OSRM_TIMEOUT)
        if r.status_code == 200:
            data = r.json()
            if data.get("code") == "Ok":
                return data.get("distances")  # matrix in metres
    except Exception as e:
        logger.debug("OSRM table failed (%s): %s", base_url, e)
    return None


def road_distance(lat1: float, lng1: float,
                  lat2: float, lng2: float) -> Tuple[float, float, str]:
    """
    Get road distance and travel time between two points.

    Returns:
        (distance_m, duration_min, source)
        source = "osrm_local" | "osrm_public" | "haversine"
    """
    # Try self-hosted first
    result = _call_osrm(OSRM_LOCAL, lat1, lng1, lat2, lng2)
    if result:
        logger.debug("OSRM local: %.0fm %.1fmin", result[0], result[1])
        return result[0], result[1], "osrm_local"

    # Try public demo server
    result = _call_osrm(OSRM_PUBLIC, lat1, lng1, lat2, lng2)
    if result:
        logger.debug("OSRM public: %.0fm %.1fmin", result[0], result[1])
        return result[0], result[1], "osrm_public"

    # Haversine fallback with road factor
    dist = _haversine(lat1, lng1, lat2, lng2) * 1.35
    dur  = (dist / 1000 / 28) * 60   # 28 km/h Bangalore average
    logger.debug("Haversine fallback: %.0fm %.1fmin", dist, dur)
    return dist, dur, "haversine"


def route_distance(stops: List[Tuple[float, float]],
                   office_lat: float, office_lng: float,
                   trip_type: str = "login") -> Tuple[float, float, str]:
    """
    Total road distance and time for a multi-stop route.
    LOGIN:  office → stops[0] → stops[1] → ... → office
    LOGOUT: office → stops[0] → stops[1] → ... → stops[-1] (home)
    """
    if not stops:
        return 0.0, 0.0, "haversine"

    points = [(office_lat, office_lng)] + list(stops)
    if trip_type == "login":
        points.append((office_lat, office_lng))

    total_dist = 0.0
    total_dur  = 0.0
    source     = "haversine"

    for i in range(len(points) - 1):
        d, t, s = road_distance(points[i][0], points[i][1],
                                 points[i+1][0], points[i+1][1])
        total_dist += d
        total_dur  += t
        if "osrm" in s:
            source = s

    return total_dist, total_dur, source


def batch_to_office(employee_coords: List[Tuple[float, float]],
                    office_lat: float, office_lng: float
                    ) -> List[Tuple[float, float, str]]:
    """
    Distance from each employee home to office.
    Tries OSRM table call for efficiency, falls back to individual calls.
    Returns list of (distance_m, duration_min, source).
    """
    if not employee_coords:
        return []

    # Try OSRM table (all employees + office as last point)
    all_coords = employee_coords + [(office_lat, office_lng)]
    office_idx = len(all_coords) - 1

    for base_url in [OSRM_LOCAL, OSRM_PUBLIC]:
        try:
            coord_str = ";".join(f"{lng},{lat}" for lat, lng in all_coords)
            url = f"{base_url}/table/v1/driving/{coord_str}"
            r   = requests.get(url,
                    params={"sources": ";".join(str(i) for i in range(len(employee_coords))),
                            "destinations": str(office_idx),
                            "annotations": "distance,duration"},
                    timeout=OSRM_TIMEOUT)
            if r.status_code == 200:
                data = r.json()
                if data.get("code") == "Ok":
                    dists = data.get("distances", [[]])[0] if "distances" in data else None
                    durs  = data.get("durations", [[]])[0] if "durations" in data else None
                    source = "osrm_local" if "localhost" in base_url else "osrm_public"
                    if dists:
                        return [(d, (durs[i]/60 if durs else (d/1000/28)*60), source)
                                for i, d in enumerate(dists)]
        except Exception as e:
            logger.debug("OSRM batch failed: %s", e)

    # Fallback: individual calls
    results = []
    for lat, lng in employee_coords:
        d, t, s = road_distance(lat, lng, office_lat, office_lng)
        results.append((d, t, s))
    return results


def server_status() -> dict:
    """Check which OSRM servers are reachable."""
    status = {}
    for name, url in [("local", OSRM_LOCAL), ("public", OSRM_PUBLIC)]:
        try:
            r = requests.get(f"{url}/route/v1/driving/77.5946,12.9716;77.6603,12.8456",
                             params={"overview": "false"}, timeout=3)
            status[name] = {"reachable": r.status_code == 200, "url": url}
        except Exception as e:
            status[name] = {"reachable": False, "url": url, "error": str(e)[:80]}
    return status
