"""
Trip Chain Scheduler v8
========================
Uses 3-layer distance architecture:
- Dead km checks    → Haversine (instant, clustering-level accuracy)
- Route distances   → OSRM (real roads, cached, free)
- Final trip ETA    → Google Maps (1 call per committed trip, live traffic)
"""
import logging, uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from services.scheduler.demand_builder import TripDemand, _hav, _pt, _t2m
from services.distance import (
    haversine, haversine_km,
    road_distance_m, travel_time_min,
    route_road_distance, gmaps_eta_minutes
)

logger = logging.getLogger(__name__)


@dataclass
class Trip:
    trip_id: str; trip_type: str; vehicle_id: str; driver_id: str
    demand_id: str; departure_time: str; arrival_time: str
    employees: List[Dict]; stop_sequence: List[Dict]
    total_distance_m: float; dead_distance_m: float
    is_first_trip: bool; shift_time: str; estimated_duration_min: int
    cost_inr: float = 0.0; escort_required: bool = False
    escort_id: Optional[str] = None; distance_source: str = "osrm"
    gmaps_eta_min: Optional[float] = None

    @property
    def female_count(self):
        return sum(1 for e in self.employees if e.get("gender","").lower() in ("female","f","woman","women"))
    @property
    def passenger_count(self): return len(self.employees)


@dataclass
class VehicleShift:
    vehicle_id: str; driver_id: str; driver_name: str
    vehicle_type: str; vehicle_number: str; passenger_capacity: int
    shift_start: str; shift_end: str; home_lat: float; home_lng: float
    trips: List[Trip] = field(default_factory=list)
    current_time_min: int = 0; is_at_office: bool = False
    total_dead_km: float = 0.0; total_road_km: float = 0.0

    @property
    def total_trips(self): return len(self.trips)
    @property
    def shift_duration_min(self):
        s=_t2m(self.shift_start); e=_t2m(self.shift_end) or 24*60
        return (e-s)%(24*60) or 24*60
    @property
    def active_min(self): return sum(t.estimated_duration_min for t in self.trips)
    @property
    def utilization_pct(self):
        d=self.shift_duration_min
        return round((self.active_min/d*100) if d>0 else 0, 1)
    @property
    def idle_min(self): return max(0, self.shift_duration_min - self.active_min)


class TripChainScheduler:

    def __init__(self, config, fleet_df, office_lat: float, office_lng: float):
        self.config     = config
        self.fleet_df   = fleet_df
        self.office_lat = office_lat
        self.office_lng = office_lng
        logger.info(
            "TripChainScheduler v8 ready | office=(%.4f,%.4f) | "
            "dead_km_limit=%.0f | max_trips=%d | mode=%s",
            office_lat, office_lng,
            config.vehicle.max_dead_km_per_trip,
            config.vehicle.max_trips_per_shift,
            config.vehicle.capacity_mode
        )

    def schedule(self, demands: List[TripDemand]) -> Tuple[List[VehicleShift], List[TripDemand]]:
        shifts     = self._init_shifts()
        unassigned = []
        pending    = sorted(demands, key=lambda d: _t2m(d.departure_time))
        logger.info("Scheduling %d demands across %d vehicles", len(pending), len(shifts))

        for demand in pending:
            if not self._assign(demand, shifts):
                unassigned.append(demand)

        active = sum(1 for vs in shifts if vs.trips)
        logger.info("Done: %d/%d assigned | %d active vehicles | %d unassigned",
                    len(pending)-len(unassigned), len(pending), active, len(unassigned))
        return shifts, unassigned

    def _assign(self, demand: TripDemand, shifts: List[VehicleShift]) -> bool:
        dep_min = _t2m(demand.departure_time)
        needed  = demand.count

        from services.safety import is_night_shift
        if demand.female_count > 0 and self.config.safety.escort_seat_reserved and is_night_shift(demand.target_time):
            needed += 1

        candidates = []
        for vs in shifts:
            s_min = _t2m(vs.shift_start)
            e_min = _t2m(vs.shift_end) or 24*60
            if not (s_min <= dep_min <= e_min):                          continue
            if vs.passenger_capacity < needed:                            continue
            if vs.total_trips >= self.config.vehicle.max_trips_per_shift: continue
            if vs.current_time_min > dep_min + 10:                       continue

            idle = dep_min - vs.current_time_min
            if vs.trips and idle > self.config.vehicle.max_idle_between_trips_min: continue

            # ── Layer 1: Haversine for dead km check (instant) ──
            if not vs.trips:
                dead_km = haversine_km(vs.home_lat, vs.home_lng,
                                       demand.cluster_center[0], demand.cluster_center[1])
                # Use road factor (1.35) adjusted limit for haversine check
                if dead_km > self.config.vehicle.max_dead_km_per_shift / 1.35: continue
            else:
                dead_km = haversine_km(self.office_lat, self.office_lng,
                                       demand.cluster_center[0], demand.cluster_center[1])
                if dead_km > self.config.vehicle.max_dead_km_per_trip / 1.35: continue

            score = (
                dead_km / self.config.vehicle.max_dead_km_per_trip * 0.4 +
                (idle / max(self.config.vehicle.max_idle_between_trips_min, 1)) * 0.3 +
                (1 - vs.utilization_pct / 100) * 0.3 +
                (-0.3 if demand.has_vip else 0)
            )
            candidates.append((score, vs, dead_km))

        if not candidates:
            return False

        candidates.sort(key=lambda x: x[0])
        _, best, dead_km = candidates[0]
        trip = self._build_trip(best, demand, dead_km)
        best.trips.append(trip)
        best.total_dead_km += dead_km
        best.total_road_km += trip.total_distance_m / 1000
        best.current_time_min = _t2m(trip.arrival_time)
        best.is_at_office = True
        return True

    def _build_trip(self, vs: VehicleShift, demand: TripDemand, dead_km: float) -> Trip:
        is_first = not bool(vs.trips)

        # Optimise stop order (nearest-neighbour)
        stops       = self._nn_stops(demand.employees)
        stop_coords = [(e.get("latitude",0), e.get("longitude",0)) for e in stops]

        # ── Layer 2: OSRM for route distance (cached, free) ──
        road_dist, road_dur, = route_road_distance(
            stop_coords, self.office_lat, self.office_lng, demand.trip_type
        )
        dead_dist_m   = road_distance_m(
            vs.home_lat, vs.home_lng,
            demand.cluster_center[0], demand.cluster_center[1]
        ) if is_first else haversine(
            self.office_lat, self.office_lng,
            demand.cluster_center[0], demand.cluster_center[1]
        ) * 1.35

        total_dist = road_dist + dead_dist_m
        traffic_buf = self.config.shift.traffic_buffer_pct
        dur_min     = int(road_dur * (1 + traffic_buf)) + demand.count * 3

        # ── Layer 3: Google Maps — final ETA per committed trip ──
        gmaps_eta = None
        if stop_coords:
            gmaps_eta = gmaps_eta_minutes(
                demand.cluster_center[0], demand.cluster_center[1],
                self.office_lat, self.office_lng
            )
            if gmaps_eta:
                # Replace duration with live traffic estimate
                dur_min = int(gmaps_eta * (1 + traffic_buf * 0.5)) + demand.count * 3
                logger.info("Trip %s: using Google ETA %.1f min (traffic-aware)",
                            demand.demand_id[:8], gmaps_eta)

        dep_dt = _pt(demand.departure_time) or datetime.now()
        arr_dt = dep_dt + timedelta(minutes=dur_min)

        # Cost — mode aware
        rate   = self._get_rate(vs.vehicle_type)
        cost   = round((total_dist / 1000) * rate, 2)

        # Safety
        from services.safety import is_night_shift
        esc = (self.config.safety.enforce_women_safety
               and is_night_shift(demand.target_time)
               and demand.female_count > 0
               and (demand.count == demand.female_count or demand.female_count == 1))

        return Trip(
            trip_id              = str(uuid.uuid4()),
            trip_type            = demand.trip_type,
            vehicle_id           = vs.vehicle_id,
            driver_id            = vs.driver_id,
            demand_id            = demand.demand_id,
            departure_time       = demand.departure_time,
            arrival_time         = arr_dt.strftime("%H:%M"),
            employees            = demand.employees,
            stop_sequence        = [
                {"order": i+1, "employee_id": e.get("id"), "name": e.get("name",""),
                 "latitude": e.get("latitude"), "longitude": e.get("longitude"),
                 "gender": e.get("gender","unknown"),
                 "is_female": e.get("gender","").lower() in ("female","f","woman","women")}
                for i, e in enumerate(stops)
            ],
            total_distance_m     = round(total_dist, 1),
            dead_distance_m      = round(dead_dist_m, 1),
            is_first_trip        = is_first,
            shift_time           = demand.target_time,
            estimated_duration_min = dur_min,
            cost_inr             = cost,
            escort_required      = esc,
            distance_source      = "osrm+gmaps" if gmaps_eta else "osrm",
            gmaps_eta_min        = round(gmaps_eta, 1) if gmaps_eta else None,
        )

    def _get_rate(self, vehicle_type: str) -> float:
        base = self.config.cost.rates_per_km.get(
            vehicle_type, self.config.cost.rates_per_km.get("default", 16))
        return round(base * 1.15, 2) if self.config.vehicle.capacity_mode == "comfort" else base

    def _init_shifts(self) -> List[VehicleShift]:
        from services.vehicle_config import get_passenger_capacity
        shifts = []
        df = self.fleet_df
        if "status" in df.columns:
            df = df[df["status"].astype(str).str.lower() == "available"]
        for _, row in df.iterrows():
            vtype = str(row.get("vehicle_type","suv")).strip().lower()
            cap   = get_passenger_capacity(vtype, self.config.vehicle.capacity_mode)
            af    = str(row.get("available_from","00:00"))
            at    = str(row.get("available_to","23:59"))
            shifts.append(VehicleShift(
                vehicle_id=str(row.get("id","")), driver_id=str(row.get("id","")),
                driver_name=str(row.get("driver_name","")), vehicle_type=vtype,
                vehicle_number=str(row.get("vehicle_number","")), passenger_capacity=cap,
                shift_start=af, shift_end=at,
                home_lat=float(row.get("home_latitude",self.office_lat)),
                home_lng=float(row.get("home_longitude",self.office_lng)),
                current_time_min=_t2m(af),
            ))
        return shifts

    def _nn_stops(self, employees: List[Dict]) -> List[Dict]:
        if len(employees) <= 1: return employees
        unv   = list(employees)
        start = min(unv, key=lambda e: haversine(e.get("latitude",0), e.get("longitude",0),
                                                  self.office_lat, self.office_lng))
        unv.remove(start); route = [start]
        while unv:
            cur = route[-1]
            nxt = min(unv, key=lambda e: haversine(cur.get("latitude",0), cur.get("longitude",0),
                                                    e.get("latitude",0), e.get("longitude",0)))
            route.append(nxt); unv.remove(nxt)
        return route


def get_schedule_summary(vehicle_shifts: List[VehicleShift],
                          unassigned: List[TripDemand]) -> Dict:
    active      = [vs for vs in vehicle_shifts if vs.trips]
    total_trips = sum(vs.total_trips for vs in active)
    total_emp   = sum(sum(t.passenger_count for t in vs.trips) for vs in active)
    total_dead  = sum(vs.total_dead_km for vs in active)
    total_road  = sum(vs.total_road_km for vs in active)
    avg_util    = sum(vs.utilization_pct for vs in active) / len(active) if active else 0
    total_cost  = sum(sum(t.cost_inr for t in vs.trips) for vs in active)
    osrm_trips  = sum(1 for vs in active for t in vs.trips if "osrm" in t.distance_source)
    gmaps_trips = sum(1 for vs in active for t in vs.trips if t.gmaps_eta_min is not None)

    return {
        "vehicles_active":         len(active),
        "vehicles_idle":           len(vehicle_shifts) - len(active),
        "total_trips":             total_trips,
        "total_employees_served":  total_emp,
        "total_dead_km":           round(total_dead, 2),
        "total_road_km":           round(total_road, 2),
        "avg_utilization_pct":     round(avg_util, 1),
        "avg_trips_per_vehicle":   round(total_trips/len(active), 1) if active else 0,
        "total_cost_inr":          round(total_cost, 2),
        "unassigned_demands":      len(unassigned),
        "unassigned_employees":    sum(d.count for d in unassigned),
        "efficiency_rating":       "Excellent" if avg_util>=75 else "Good" if avg_util>=60 else "Fair" if avg_util>=45 else "Poor",
        "distance_source":         f"OSRM ({osrm_trips} trips) + Google Maps ETA ({gmaps_trips} trips)",
        "google_maps_calls":       gmaps_trips,
        "osrm_trips":              osrm_trips,
    }
