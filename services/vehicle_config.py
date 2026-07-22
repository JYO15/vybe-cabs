"""
Vehicle Configuration
======================
Single source of truth for vehicle capacities, categories, preferences,
and cost vs comfort mode behaviour.

Cost mode   — maximise passengers per vehicle (fill it up)
Comfort mode — premium service: fewer passengers, higher rate, prefer SUVs
"""
import logging
import pandas as pd
logger = logging.getLogger(__name__)

# ── Vehicle specs ─────────────────────────────────────────────────────────────
VEHICLE_SPECS = {
    "dzire":   {"total_seats": 5,  "cost_capacity": 4,  "comfort_capacity": 3,  "category": "sedan", "comfort_eligible": False},
    "wagonr":  {"total_seats": 5,  "cost_capacity": 4,  "comfort_capacity": 3,  "category": "sedan", "comfort_eligible": False},
    "swift":   {"total_seats": 5,  "cost_capacity": 4,  "comfort_capacity": 3,  "category": "sedan", "comfort_eligible": False},
    "ertiga":  {"total_seats": 7,  "cost_capacity": 6,  "comfort_capacity": 5,  "category": "suv",   "comfort_eligible": True},
    "innova":  {"total_seats": 8,  "cost_capacity": 7,  "comfort_capacity": 6,  "category": "suv",   "comfort_eligible": True},
    "crysta":  {"total_seats": 8,  "cost_capacity": 7,  "comfort_capacity": 6,  "category": "suv",   "comfort_eligible": True},
    "tempo":   {"total_seats": 13, "cost_capacity": 12, "comfort_capacity": 10, "category": "tempo", "comfort_eligible": False},
    "minibus": {"total_seats": 20, "cost_capacity": 19, "comfort_capacity": 16, "category": "bus",   "comfort_eligible": False},
    # Aliases
    "sedan":   {"total_seats": 5,  "cost_capacity": 4,  "comfort_capacity": 3,  "category": "sedan", "comfort_eligible": False},
    "suv":     {"total_seats": 7,  "cost_capacity": 6,  "comfort_capacity": 5,  "category": "suv",   "comfort_eligible": True},
    "bus":     {"total_seats": 20, "cost_capacity": 19, "comfort_capacity": 16, "category": "bus",   "comfort_eligible": False},
}

# ── Vehicle preference keys ───────────────────────────────────────────────────
PREFS = {
    "all":        {"label": "All types",       "allowed": ["sedan", "suv", "tempo", "bus"]},
    "sedan_only": {"label": "Sedan only",      "allowed": ["sedan"]},
    "suv_only":   {"label": "SUV only",        "allowed": ["suv"]},
    "sedan_suv":  {"label": "Sedan + SUV",     "allowed": ["sedan", "suv"]},
    "suv_tempo":  {"label": "SUV + Tempo",     "allowed": ["suv", "tempo"]},
    "tempo_only": {"label": "Tempo only",      "allowed": ["tempo"]},
    "bus_only":   {"label": "Bus only",        "allowed": ["bus"]},
}


def get_passenger_capacity(vtype: str, mode: str = "cost") -> int:
    """Passenger capacity after driver seat removed. Mode-aware."""
    spec = VEHICLE_SPECS.get(str(vtype).strip().lower())
    if not spec:
        return 4
    return spec["cost_capacity"] if mode == "cost" else spec["comfort_capacity"]


def get_vehicle_category(vtype: str) -> str:
    return VEHICLE_SPECS.get(str(vtype).strip().lower(), {}).get("category", "sedan")


def is_comfort_eligible(vtype: str) -> bool:
    """Sedans and tempos are NOT comfort-eligible — only SUVs are."""
    return VEHICLE_SPECS.get(str(vtype).strip().lower(), {}).get("comfort_eligible", False)


def enrich_fleet(df: pd.DataFrame, mode: str = "cost") -> pd.DataFrame:
    """
    Adds passenger_capacity, vehicle_category, comfort_eligible columns.
    In comfort mode, sedans and tempos are deprioritised (lower score in scheduler).
    """
    df = df.copy()
    df["vehicle_type"] = df["vehicle_type"].astype(str).str.strip().str.lower()
    if "priority_mode" not in df.columns:
        df["priority_mode"] = mode

    # Use per-vehicle priority_mode if present, else company mode
    df["effective_mode"] = df["priority_mode"].fillna(mode).str.strip().str.lower()
    df["effective_mode"] = df["effective_mode"].apply(lambda m: m if m in ("cost", "comfort") else mode)

    df["passenger_capacity"]  = df.apply(
        lambda r: get_passenger_capacity(r["vehicle_type"], r["effective_mode"]), axis=1
    )
    df["vehicle_category"]    = df["vehicle_type"].apply(get_vehicle_category)
    df["comfort_eligible"]    = df["vehicle_type"].apply(is_comfort_eligible)

    # In comfort mode: mark sedans and tempos as lower priority
    if mode == "comfort":
        df["comfort_score"] = df["comfort_eligible"].apply(lambda x: 1.0 if x else 0.5)
    else:
        df["comfort_score"] = 1.0

    logger.info(
        "Fleet enriched: %d vehicles | mode=%s | sedan=%d suv=%d tempo=%d",
        len(df),
        mode,
        (df["vehicle_category"] == "sedan").sum(),
        (df["vehicle_category"] == "suv").sum(),
        (df["vehicle_category"] == "tempo").sum(),
    )
    return df


def filter_fleet_by_preference(df: pd.DataFrame, pref: str = "all") -> pd.DataFrame:
    """Filter fleet to only allowed vehicle categories."""
    if df is None or df.empty:
        return pd.DataFrame()
    allowed = PREFS.get(pref, PREFS["all"])["allowed"]
    if "vehicle_category" not in df.columns:
        df = enrich_fleet(df)
    filtered = df[df["vehicle_category"].isin(allowed)].copy()
    if filtered.empty:
        logger.warning("No vehicles matched preference '%s' — returning full fleet", pref)
        return df
    return filtered


def filter_fleet_by_comfort(df: pd.DataFrame, mode: str = "cost") -> pd.DataFrame:
    """
    In comfort mode: sort SUVs first, then sedans.
    In cost mode: sort by capacity descending (fill big vehicles first).
    """
    if df is None or df.empty:
        return df
    if mode == "comfort":
        # SUVs first, then sedans — tempos/buses last
        cat_order = {"suv": 0, "sedan": 1, "tempo": 2, "bus": 3}
        df = df.copy()
        df["_sort"] = df["vehicle_category"].map(cat_order).fillna(9)
        df = df.sort_values("_sort").drop(columns=["_sort"])
    else:
        # Cost mode: largest capacity first (fill tempos/SUVs first)
        df = df.sort_values("passenger_capacity", ascending=False)
    return df


def validate_fleet_capacity(df: pd.DataFrame, emp_count: int, pref: str = "all") -> dict:
    f = filter_fleet_by_preference(df, pref)
    if "status" in f.columns:
        f = f[f["status"].astype(str).str.lower() == "available"]
    if "passenger_capacity" not in f.columns:
        f = enrich_fleet(f)
    total = int(f["passenger_capacity"].sum()) if not f.empty else 0
    ok = total >= emp_count
    return {
        "valid":               ok,
        "employee_count":      emp_count,
        "fleet_vehicles":      len(f),
        "total_fleet_capacity":total,
        "shortfall":           max(0, emp_count - total),
        "message":             f"Fleet OK: {total} seats for {emp_count} employees"
                               if ok else f"INSUFFICIENT: {emp_count} employees but only {total} seats",
    }


def get_preference_options():
    return [{"key": k, "label": v["label"], "categories": v["allowed"]} for k, v in PREFS.items()]
