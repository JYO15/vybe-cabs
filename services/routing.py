"""
Route generation service.

For each cluster of employees, generate a pickup order using the
Nearest Neighbour heuristic starting from the geographically first point.
"""

import logging
import uuid
from typing import List, Dict, Any

from services.distance import get_distance_matrix, haversine

logger = logging.getLogger(__name__)


def generate_routes(
    clusters_by_shift: Dict[str, List[List[dict]]],
) -> List[Dict[str, Any]]:
    """
    Generate ordered pickup routes for all clusters across all shifts.

    Args:
        clusters_by_shift: output from clustering.cluster_employees()

    Returns:
        List of route dicts:
        {
            "route_id": str,
            "shift_time": str,
            "stops": [{"employee_id": ..., "latitude": ..., "longitude": ..., "order": int}, ...],
            "total_distance_m": float,
            "first_pickup": {"latitude": float, "longitude": float},
        }
    """
    routes = []

    for shift_time, clusters in clusters_by_shift.items():
        for cluster in clusters:
            if not cluster:
                continue

            ordered_stops, total_dist = _nearest_neighbour(cluster)

            route = {
                "route_id": str(uuid.uuid4()),
                "shift_time": shift_time,
                "stops": [
                    {
                        "order": idx + 1,
                        "employee_id": stop["id"],
                        "latitude": stop["latitude"],
                        "longitude": stop["longitude"],
                    }
                    for idx, stop in enumerate(ordered_stops)
                ],
                "total_distance_m": round(total_dist, 2),
                "first_pickup": {
                    "latitude": ordered_stops[0]["latitude"],
                    "longitude": ordered_stops[0]["longitude"],
                },
            }
            routes.append(route)
            logger.info(
                "Route %s | shift=%s | stops=%d | dist=%.0f m",
                route["route_id"][:8],
                shift_time,
                len(ordered_stops),
                total_dist,
            )

    return routes


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _nearest_neighbour(employees: List[dict]) -> tuple:
    """
    Nearest Neighbour heuristic.

    Starts from the employee with the lowest latitude (southernmost), then
    greedily picks the closest unvisited employee.

    Returns:
        (ordered list of employee dicts, total distance in metres)
    """
    if len(employees) == 1:
        return employees, 0.0

    unvisited = list(employees)

    # Start from southernmost point (lowest lat) as a deterministic seed
    start = min(unvisited, key=lambda e: e["latitude"])
    unvisited.remove(start)
    route = [start]
    total_dist = 0.0

    while unvisited:
        current = route[-1]
        origins = [(current["latitude"], current["longitude"])]
        destinations = [(e["latitude"], e["longitude"]) for e in unvisited]

        dist_matrix = get_distance_matrix(origins, destinations)
        distances = dist_matrix[0]  # single origin row

        nearest_idx = int(min(range(len(distances)), key=lambda i: distances[i]))
        nearest_dist = distances[nearest_idx]

        route.append(unvisited[nearest_idx])
        total_dist += nearest_dist
        unvisited.pop(nearest_idx)

    return route, total_dist
