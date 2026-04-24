"""
Lightweight validators for uploaded CSVs.
"""

import pandas as pd

EMPLOYEE_COLS = {"id", "latitude", "longitude", "shift_time"}
DRIVER_COLS = {"id", "home_latitude", "home_longitude", "available_from", "available_to"}
VEHICLE_COLS = {"id", "capacity", "driver_id"}


def validate_employees(df: pd.DataFrame) -> None:
    _check_cols(df, EMPLOYEE_COLS, "employees")
    df["latitude"] = pd.to_numeric(df["latitude"], errors="coerce")
    df["longitude"] = pd.to_numeric(df["longitude"], errors="coerce")
    if df["latitude"].isna().any() or df["longitude"].isna().any():
        raise ValueError("Employees CSV contains non-numeric latitude/longitude values.")


def validate_drivers(df: pd.DataFrame) -> None:
    _check_cols(df, DRIVER_COLS, "drivers")
    for col in ("home_latitude", "home_longitude"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    if df["home_latitude"].isna().any() or df["home_longitude"].isna().any():
        raise ValueError("Drivers CSV contains non-numeric coordinate values.")


def validate_vehicles(df: pd.DataFrame) -> None:
    _check_cols(df, VEHICLE_COLS, "vehicles")
    df["capacity"] = pd.to_numeric(df["capacity"], errors="coerce")
    if df["capacity"].isna().any():
        raise ValueError("Vehicles CSV contains non-numeric capacity values.")


def _check_cols(df: pd.DataFrame, required: set, name: str) -> None:
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"{name} CSV is missing required columns: {missing}")
