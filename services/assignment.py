"""
Driver assignment and duty creation service.

For each route:
1. Find drivers whose availability window covers the shift time.
2. Among eligible drivers, pick the one closest to the route's first pickup.
3. Assign a vehicle (matching driver's assigned vehicle).
4. Create a duty record.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pandas as pd

from services.distance import haversine

logger = logging.getLogger(__name__)

# Assumed average speed in km/h for rough time estimation
AVG_SPEED_KMH = 30
# Assumed time per pickup stop in minutes
STOP_TIME_MIN = 3


def assign_drivers_and_create_duties(
    routes: List[Dict[str, Any]],
    drivers_df: pd.DataFrame,
    vehicles_df: pd.DataFrame,
) -> tuple:
    """
    Assign drivers to routes and produce duty plans.

    Args:
        routes:      list of route dicts from routing.generate_routes()
        drivers_df:  DataFrame [id, home_latitude, home_longitude, available_from, available_to]
        vehicles_df: DataFrame [id, capacity, driver_id]

    Returns:
        (updated_routes, duties)

        updated_routes: original route dicts enriched with driver_id, vehicle_id, dead_km
        duties: list of duty dicts
    """
    _validate_drivers(drivers_df)
    _validate_vehicles(vehicles_df)

    # Build driver → vehicle lookup
    driver_vehicle: Dict[str, str] = {}
    for _, row in vehicles_df.iterrows():
        driver_vehicle[str(row["driver_id"])] = str(row["id"])

    available_drivers = set(drivers_df["id"].astype(str).tolist())

    updated_routes = []
    duties = []

    for route in routes:
        shift_time_str = route["shift_time"]
        first_pickup = route["first_pickup"]

        eligible = _get_eligible_drivers(drivers_df, shift_time_str, available_drivers)

        if not eligible:
            logger.warning(
                "Route %s (shift=%s): no eligible drivers available.",
                route["route_id"][:8], shift_time_str,
            )
            route = {**route, "driver_id": None, "vehicle_id": None, "dead_distance_m": None}
            updated_routes.append(route)
            continue

        best_driver, dead_dist = _closest_driver(eligible, first_pickup)

        # Mark driver as used
        available_drivers.discard(str(best_driver["id"]))

        vehicle_id = driver_vehicle.get(str(best_driver["id"]))

        enriched_route = {
            **route,
            "driver_id": str(best_driver["id"]),
            "vehicle_id": vehicle_id,
            "dead_distance_m": round(dead_dist, 2),
        }
        updated_routes.append(enriched_route)

        duty = _create_duty(enriched_route, best_driver, shift_time_str)
        duties.append(duty)

        logger.info(
            "Route %s → Driver %s (dead=%.0f m, veh=%s)",
            route["route_id"][:8], best_driver["id"], dead_dist, vehicle_id,
        )

    return updated_routes, duties


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _validate_drivers(df: pd.DataFrame) -> None:
    required = {"id", "home_latitude", "home_longitude", "available_from", "available_to"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Drivers CSV missing columns: {missing}")


def _validate_vehicles(df: pd.DataFrame) -> None:
    required = {"id", "capacity", "driver_id"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Vehicles CSV missing columns: {missing}")


def _parse_time(t: str) -> Optional[datetime]:
    """Parse HH:MM or HH:MM:SS string into a datetime (date = today)."""
    t = str(t).strip()
    for fmt in ("%H:%M", "%H:%M:%S"):
        try:
            return datetime.strptime(t, fmt)
        except ValueError:
            continue
    return None


def _get_eligible_drivers(
    drivers_df: pd.DataFrame,
    shift_time_str: str,
    available_driver_ids: set,
) -> List[dict]:
    """
    Return drivers whose availability window includes the shift time AND
    who have not yet been assigned.
    """
    shift_dt = _parse_time(shift_time_str)
    eligible = []

    for _, row in drivers_df.iterrows():
        driver_id = str(row["id"])
        if driver_id not in available_driver_ids:
            continue

        if shift_dt is None:
            # If we can't parse shift time, include all available drivers
            eligible.append(row.to_dict())
            continue

        avail_from = _parse_time(str(row.get("available_from", "00:00")))
        avail_to = _parse_time(str(row.get("available_to", "23:59")))

        if avail_from is None or avail_to is None:
            eligible.append(row.to_dict())
            continue

        if avail_from <= shift_dt <= avail_to:
            eligible.append(row.to_dict())

    return eligible


def _closest_driver(
    drivers: List[dict],
    first_pickup: Dict[str, float],
) -> tuple:
    """Return (driver_dict, distance_m) for the driver closest to first_pickup."""
    pickup_lat = first_pickup["latitude"]
    pickup_lng = first_pickup["longitude"]

    best = None
    best_dist = float("inf")

    for d in drivers:
        dist = haversine(d["home_latitude"], d["home_longitude"], pickup_lat, pickup_lng)
        if dist < best_dist:
            best_dist = dist
            best = d

    return best, best_dist


def _create_duty(
    route: Dict[str, Any],
    driver: dict,
    shift_time_str: str,
) -> Dict[str, Any]:
    """Build a duty record from an assigned route."""
    shift_dt = _parse_time(shift_time_str)

    n_stops = len(route.get("stops", []))
    total_dist_km = (route.get("total_distance_m", 0) + route.get("dead_distance_m", 0)) / 1000
    drive_minutes = (total_dist_km / AVG_SPEED_KMH) * 60
    stop_minutes = n_stops * STOP_TIME_MIN
    duration_minutes = int(drive_minutes + stop_minutes)

    if shift_dt:
        # Driver leaves home early enough to reach first pickup by shift_time
        dead_km = route.get("dead_distance_m", 0) / 1000
        dead_travel_min = int((dead_km / AVG_SPEED_KMH) * 60)
        start_dt = shift_dt - timedelta(minutes=dead_travel_min)
        end_dt = shift_dt + timedelta(minutes=int(drive_minutes + stop_minutes))
        start_str = start_dt.strftime("%H:%M")
        end_str = end_dt.strftime("%H:%M")
    else:
        start_str = shift_time_str
        end_str = "N/A"

    return {
        "duty_id": str(uuid.uuid4()),
        "driver_id": str(driver["id"]),
        "route_id": route["route_id"],
        "vehicle_id": route.get("vehicle_id"),
        "shift_time": shift_time_str,
        "estimated_start": start_str,
        "estimated_end": end_str,
        "duration_minutes": duration_minutes,
        "n_stops": n_stops,
        "dead_distance_m": route.get("dead_distance_m"),
        "total_distance_m": route.get("total_distance_m"),
    }
