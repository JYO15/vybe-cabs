"""
Vybe Cabs – Employee Transportation Routing & Deployment Engine
FastAPI entry point.
"""

import io
import logging
from typing import List

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from models.state import Duty, GenerateRoutesResponse, Route, Stop, state
from services.clustering import cluster_employees
from services.routing import generate_routes
from services.assignment import assign_drivers_and_create_duties
from utils.export import export_duties_csv, export_routes_csv
from utils.validators import validate_drivers, validate_employees, validate_vehicles

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s – %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("vybe_cabs")

# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------
app = FastAPI(
    title="Vybe Cabs – Routing Engine",
    description="Internal Employee Transportation Routing & Deployment Engine",
    version="1.0.0",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _read_csv(upload: UploadFile) -> pd.DataFrame:
    content = upload.file.read()
    return pd.read_csv(io.StringIO(content.decode("utf-8")))


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/", tags=["health"])
def root():
    return {"status": "ok", "service": "Vybe Cabs Routing Engine"}


@app.post("/upload-data", tags=["data"])
async def upload_data(
    employees: UploadFile = File(..., description="employees.csv"),
    drivers: UploadFile = File(..., description="drivers.csv"),
    vehicles: UploadFile = File(..., description="vehicles.csv"),
):
    """
    Upload employee, driver, and vehicle CSVs.
    All three files must be provided in one request.
    """
    try:
        emp_df = _read_csv(employees)
        drv_df = _read_csv(drivers)
        veh_df = _read_csv(vehicles)

        validate_employees(emp_df)
        validate_drivers(drv_df)
        validate_vehicles(veh_df)

        state.employees_df = emp_df
        state.drivers_df = drv_df
        state.vehicles_df = veh_df
        state.reset_routes()

        logger.info(
            "Data loaded – employees=%d, drivers=%d, vehicles=%d",
            len(emp_df), len(drv_df), len(veh_df),
        )

        return {
            "message": "Data uploaded successfully.",
            "employees": len(emp_df),
            "drivers": len(drv_df),
            "vehicles": len(veh_df),
        }

    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.exception("Unexpected error during upload")
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/generate-routes", response_model=GenerateRoutesResponse, tags=["engine"])
def generate_routes_endpoint():
    """
    Run the full routing pipeline:
    clustering → route ordering → driver assignment → duty creation.

    Requires /upload-data to have been called first.
    """
    if not state.data_loaded:
        raise HTTPException(
            status_code=400,
            detail="Data not loaded. Call POST /upload-data first.",
        )

    try:
        # 1. Determine vehicle capacity (use minimum across fleet for safety)
        max_cap = int(state.vehicles_df["capacity"].min())
        logger.info("Vehicle capacity cap: %d", max_cap)

        # 2. Cluster employees by shift + geography
        clusters_by_shift = cluster_employees(state.employees_df, max_capacity=max_cap)

        # 3. Generate pickup routes
        routes = generate_routes(clusters_by_shift)

        # 4. Assign drivers and create duties
        routes, duties = assign_drivers_and_create_duties(
            routes, state.drivers_df, state.vehicles_df
        )

        # 5. Persist in state
        state.routes = routes
        state.duties = duties

        # 6. Export to CSV
        export_routes_csv(routes)
        export_duties_csv(duties)

        logger.info("Pipeline complete – %d routes, %d duties", len(routes), len(duties))

        return GenerateRoutesResponse(
            routes_generated=len(routes),
            duties_created=len(duties),
            message="Routing pipeline completed successfully.",
        )

    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except Exception as exc:
        logger.exception("Pipeline error")
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/routes", tags=["output"])
def get_routes():
    """Return all generated routes with their ordered stops."""
    if not state.routes:
        raise HTTPException(status_code=404, detail="No routes generated yet.")
    return {"total": len(state.routes), "routes": state.routes}


@app.get("/duties", tags=["output"])
def get_duties():
    """Return all driver duty plans."""
    if not state.duties:
        raise HTTPException(status_code=404, detail="No duties generated yet.")
    return {"total": len(state.duties), "duties": state.duties}


@app.delete("/reset", tags=["data"])
def reset():
    """Clear all loaded data and generated routes."""
    state.__init__()
    logger.info("State reset.")
    return {"message": "State cleared."}
