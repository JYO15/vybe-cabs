"""
Standalone integration test for the Vybe Cabs routing pipeline.
Runs without FastAPI / uvicorn.
"""

import sys
import os
import json
import logging

# Make sure project root is on the path
sys.path.insert(0, os.path.dirname(__file__))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s – %(message)s",
    datefmt="%H:%M:%S",
)

import pandas as pd
from services.clustering import cluster_employees
from services.routing import generate_routes
from services.assignment import assign_drivers_and_create_duties
from utils.export import export_routes_csv, export_duties_csv

DATA_DIR = os.path.join(os.path.dirname(__file__), "data")


def load_sample_data():
    emp = pd.read_csv(os.path.join(DATA_DIR, "sample_employees.csv"))
    drv = pd.read_csv(os.path.join(DATA_DIR, "sample_drivers.csv"))
    veh = pd.read_csv(os.path.join(DATA_DIR, "sample_vehicles.csv"))
    return emp, drv, veh


def main():
    print("\n" + "=" * 60)
    print("  Vybe Cabs – Routing Engine Integration Test")
    print("=" * 60 + "\n")

    # ── 1. Load data ───────────────────────────────────────────────
    print("📂  Loading sample data …")
    emp_df, drv_df, veh_df = load_sample_data()
    print(f"    Employees : {len(emp_df)}")
    print(f"    Drivers   : {len(drv_df)}")
    print(f"    Vehicles  : {len(veh_df)}\n")

    # ── 2. Cluster ─────────────────────────────────────────────────
    max_cap = int(veh_df["capacity"].min())
    print(f"🔵  Clustering employees (capacity cap = {max_cap}) …")
    clusters_by_shift = cluster_employees(emp_df, max_capacity=max_cap)
    total_clusters = sum(len(v) for v in clusters_by_shift.values())
    for shift, clusters in clusters_by_shift.items():
        sizes = [len(c) for c in clusters]
        print(f"    Shift {shift}: {len(clusters)} cluster(s), sizes = {sizes}")
    print(f"    Total clusters: {total_clusters}\n")

    # ── 3. Route generation ────────────────────────────────────────
    print("🗺️   Generating pickup routes …")
    routes = generate_routes(clusters_by_shift)
    for r in routes:
        print(
            f"    Route {r['route_id'][:8]}… | shift={r['shift_time']} "
            f"| stops={len(r['stops'])} | dist={r['total_distance_m']:.0f} m"
        )
    print()

    # ── 4. Driver assignment ───────────────────────────────────────
    print("🚗  Assigning drivers …")
    routes, duties = assign_drivers_and_create_duties(routes, drv_df, veh_df)
    for r in routes:
        print(
            f"    Route {r['route_id'][:8]}… → driver={r.get('driver_id','UNASSIGNED')} "
            f"| vehicle={r.get('vehicle_id','—')} "
            f"| dead={r.get('dead_distance_m', 0):.0f} m"
        )
    print()

    # ── 5. Duties ──────────────────────────────────────────────────
    print("📋  Duty summary:")
    for d in duties:
        print(
            f"    Duty {d['duty_id'][:8]}… | driver={d['driver_id']} "
            f"| shift={d['shift_time']} | start={d['estimated_start']} → {d['estimated_end']} "
            f"| {d['n_stops']} stops | {d['duration_minutes']} min"
        )
    print()

    # ── 6. Export ──────────────────────────────────────────────────
    print("💾  Exporting to CSV …")
    rpath = export_routes_csv(routes)
    dpath = export_duties_csv(duties)
    print(f"    Routes CSV : {rpath}")
    print(f"    Duties CSV : {dpath}\n")

    # ── 7. JSON sample ─────────────────────────────────────────────
    print("📄  Sample route JSON:")
    if routes:
        sample = routes[0]
        print(json.dumps(sample, indent=2, default=str))

    print("\n" + "=" * 60)
    print(f"  ✅  Done – {len(routes)} routes, {len(duties)} duties created.")
    print("=" * 60 + "\n")

    assert len(routes) > 0, "No routes generated!"
    assert len(duties) > 0, "No duties created!"
    for r in routes:
        assert len(r["stops"]) <= max_cap, f"Route exceeds capacity: {r['route_id']}"
    print("  All assertions passed.\n")


if __name__ == "__main__":
    main()
