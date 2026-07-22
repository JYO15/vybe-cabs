
import pandas as pd
EMPLOYEE_COLS={"id","latitude","longitude","shift_time"}
def validate_employees(df):
    missing=EMPLOYEE_COLS-set(df.columns)
    if missing: raise ValueError(f"Employees CSV missing: {missing}")
    df["latitude"]=pd.to_numeric(df["latitude"],errors="coerce")
    df["longitude"]=pd.to_numeric(df["longitude"],errors="coerce")
    if df["latitude"].isna().any() or df["longitude"].isna().any():
        raise ValueError("Non-numeric lat/lng in employees CSV")
