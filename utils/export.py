"""
Export utilities – write route and duty plans to CSV files.
"""

import os
import csv
import logging
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "..", "data", "output")


def ensure_output_dir() -> str:
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    return OUTPUT_DIR


def export_routes_csv(routes: List[Dict[str, Any]]) -> str:
    """
    Write routes to data/output/routes.csv.
    Each stop becomes its own row.
    Returns the file path.
    """
    out_dir = ensure_output_dir()
    filepath = os.path.join(out_dir, "routes.csv")

    rows = []
    for route in routes:
        for stop in route.get("stops", []):
            rows.append({
                "route_id": route["route_id"],
                "shift_time": route["shift_time"],
                "driver_id": route.get("driver_id", ""),
                "vehicle_id": route.get("vehicle_id", ""),
                "stop_order": stop["order"],
                "employee_id": stop["employee_id"],
                "latitude": stop["latitude"],
                "longitude": stop["longitude"],
                "total_distance_m": route.get("total_distance_m", ""),
                "dead_distance_m": route.get("dead_distance_m", ""),
            })

    if not rows:
        logger.warning("No route rows to export.")
        return filepath

    fieldnames = list(rows[0].keys())
    with open(filepath, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    logger.info("Exported %d route-stop rows to %s", len(rows), filepath)
    return filepath


def export_duties_csv(duties: List[Dict[str, Any]]) -> str:
    """
    Write duties to data/output/duties.csv.
    Returns the file path.
    """
    out_dir = ensure_output_dir()
    filepath = os.path.join(out_dir, "duties.csv")

    if not duties:
        logger.warning("No duties to export.")
        return filepath

    fieldnames = list(duties[0].keys())
    with open(filepath, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(duties)

    logger.info("Exported %d duties to %s", len(duties), filepath)
    return filepath
