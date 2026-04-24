"""
Shared data models and in-memory application state.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel


# ---------------------------------------------------------------------------
# API response models
# ---------------------------------------------------------------------------

class Stop(BaseModel):
    order: int
    employee_id: Any
    latitude: float
    longitude: float


class Route(BaseModel):
    route_id: str
    shift_time: str
    driver_id: Optional[str] = None
    vehicle_id: Optional[str] = None
    stops: List[Stop]
    total_distance_m: float
    dead_distance_m: Optional[float] = None
    first_pickup: Dict[str, float]


class Duty(BaseModel):
    duty_id: str
    driver_id: str
    route_id: str
    vehicle_id: Optional[str] = None
    shift_time: str
    estimated_start: str
    estimated_end: str
    duration_minutes: int
    n_stops: int
    dead_distance_m: Optional[float] = None
    total_distance_m: Optional[float] = None


class GenerateRoutesResponse(BaseModel):
    routes_generated: int
    duties_created: int
    message: str


# ---------------------------------------------------------------------------
# In-memory application state (replaces a database for this MVP)
# ---------------------------------------------------------------------------

class AppState:
    """Singleton holding all runtime data."""

    def __init__(self):
        self.employees_df = None    # pd.DataFrame | None
        self.drivers_df = None      # pd.DataFrame | None
        self.vehicles_df = None     # pd.DataFrame | None
        self.routes: List[dict] = []
        self.duties: List[dict] = []

    def reset_routes(self):
        self.routes = []
        self.duties = []

    @property
    def data_loaded(self) -> bool:
        return (
            self.employees_df is not None
            and self.drivers_df is not None
            and self.vehicles_df is not None
        )


# Global singleton
state = AppState()
