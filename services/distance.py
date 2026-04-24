"""
Distance calculation service.
Wraps Google Maps Distance Matrix API with in-memory caching.
Falls back to Haversine when API key is not set.
"""

import os
import math
import logging
from typing import List, Tuple
import requests

logger = logging.getLogger(__name__)

# In-memory cache: (origins_key, destinations_key) -> matrix (list of lists, meters)
_distance_cache: dict = {}

GOOGLE_MAPS_API_KEY = os.getenv("GOOGLE_MAPS_API_KEY", "")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_distance_matrix(
    origins: List[Tuple[float, float]],
    destinations: List[Tuple[float, float]],
) -> List[List[float]]:
    """
    Return a 2-D matrix of distances (in meters) between every origin and
    every destination.

    If GOOGLE_MAPS_API_KEY is set, calls the Distance Matrix API.
    Otherwise falls back to Haversine straight-line distance.

    Args:
        origins:      list of (lat, lng) tuples
        destinations: list of (lat, lng) tuples

    Returns:
        matrix[i][j] = distance in meters from origins[i] to destinations[j]
    """
    cache_key = (_tuples_to_key(origins), _tuples_to_key(destinations))
    if cache_key in _distance_cache:
        logger.debug("Distance cache hit for %d×%d matrix", len(origins), len(destinations))
        return _distance_cache[cache_key]

    if GOOGLE_MAPS_API_KEY:
        matrix = _google_distance_matrix(origins, destinations)
    else:
        logger.warning(
            "GOOGLE_MAPS_API_KEY not set – using Haversine fallback."
        )
        matrix = _haversine_matrix(origins, destinations)

    _distance_cache[cache_key] = matrix
    return matrix


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Straight-line distance in meters between two GPS points."""
    R = 6_371_000  # Earth radius in metres
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def clear_cache() -> None:
    """Flush the distance cache (useful between test runs)."""
    _distance_cache.clear()


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _tuples_to_key(points: List[Tuple[float, float]]) -> tuple:
    return tuple(points)


def _haversine_matrix(
    origins: List[Tuple[float, float]],
    destinations: List[Tuple[float, float]],
) -> List[List[float]]:
    return [
        [haversine(o[0], o[1], d[0], d[1]) for d in destinations]
        for o in origins
    ]


def _google_distance_matrix(
    origins: List[Tuple[float, float]],
    destinations: List[Tuple[float, float]],
) -> List[List[float]]:
    """
    Calls Google Maps Distance Matrix API.
    Batches up to 25 origins × 25 destinations per request (API limit).
    """
    BATCH = 25
    full_matrix: List[List[float]] = [[] for _ in origins]

    for o_start in range(0, len(origins), BATCH):
        o_batch = origins[o_start : o_start + BATCH]
        for d_start in range(0, len(destinations), BATCH):
            d_batch = destinations[d_start : d_start + BATCH]

            origins_str = "|".join(f"{lat},{lng}" for lat, lng in o_batch)
            dests_str = "|".join(f"{lat},{lng}" for lat, lng in d_batch)

            try:
                resp = requests.get(
                    "https://maps.googleapis.com/maps/api/distancematrix/json",
                    params={
                        "origins": origins_str,
                        "destinations": dests_str,
                        "key": GOOGLE_MAPS_API_KEY,
                        "mode": "driving",
                        "units": "metric",
                    },
                    timeout=10,
                )
                resp.raise_for_status()
                data = resp.json()

                if data.get("status") != "OK":
                    logger.error("Google API returned status %s", data.get("status"))
                    # Fallback for this batch
                    batch_matrix = _haversine_matrix(o_batch, d_batch)
                else:
                    batch_matrix = []
                    for row in data["rows"]:
                        row_distances = []
                        for element in row["elements"]:
                            if element["status"] == "OK":
                                row_distances.append(float(element["distance"]["value"]))
                            else:
                                # Individual cell fallback
                                i = len(batch_matrix)
                                j = len(row_distances)
                                row_distances.append(
                                    haversine(
                                        o_batch[i][0], o_batch[i][1],
                                        d_batch[j][0], d_batch[j][1],
                                    )
                                )
                        batch_matrix.append(row_distances)

            except requests.RequestException as exc:
                logger.error("Google API request failed: %s – using Haversine", exc)
                batch_matrix = _haversine_matrix(o_batch, d_batch)

            # Merge batch into full matrix
            for i, row in enumerate(batch_matrix):
                full_matrix[o_start + i].extend(row)

    return full_matrix
