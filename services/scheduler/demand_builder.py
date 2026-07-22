"""
Demand Builder v8
==================
Converts employee login/logout times into TripDemand objects.

v8 changes:
- Uses DBSCAN clustering instead of KMeans
- Haversine only during clustering (zero API calls)
- Better cluster quality → fewer wasted vehicles
"""
import logging, math, uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field
import pandas as pd
logger = logging.getLogger(__name__)


@dataclass
class TripDemand:
    demand_id: str; trip_type: str; target_time: str; departure_time: str
    employees: List[Dict]; cluster_center: Tuple[float,float]=(0.0,0.0)
    zone: str=""; priority: int=1; estimated_distance_km: float=0.0
    cluster_radius_km: float=0.0; is_outlier: bool=False

    @property
    def count(self): return len(self.employees)
    @property
    def female_count(self): return sum(1 for e in self.employees if e.get("gender","").lower() in ("female","f","woman","women"))
    @property
    def has_vip(self): return any(e.get("is_vip") for e in self.employees)


def build_demand_timeline(employees_df: pd.DataFrame, config) -> List[TripDemand]:
    df = employees_df.copy()
    df["shift_time"]  = df["shift_time"].astype(str).str.strip()
    df["logout_time"] = df.get("logout_time", pd.Series([""]*len(df))).astype(str).str.strip()
    df["gender"]      = df.get("gender", pd.Series(["unknown"]*len(df))).astype(str).str.strip().str.lower()
    df["is_vip"]      = df.get("is_vip", pd.Series([0]*len(df))).fillna(0).astype(int)

    slot_min  = config.scheduler.time_slot_minutes
    buf_min   = config.shift.buffer_minutes
    traf_buf  = config.shift.traffic_buffer_pct
    max_per   = config.scheduler.max_employees_per_trip
    eps_km    = getattr(config.scheduler, "cluster_radius_km", 3.0)
    office    = config.primary_office()
    olat, olng = office.latitude, office.longitude

    demands: List[TripDemand] = []
    counter  = [0]

    def nid(t):
        counter[0] += 1
        return f"D_{t[:3].upper()}_{counter[0]:04d}"

    # ── LOGIN demands ─────────────────────────────────────────────────────────
    for slot, group in _by_slot(df, "shift_time", slot_min).items():
        emps = group.to_dict(orient="records")
        clusters = _geo_cluster(emps, max_per, eps_km)
        for cl in clusters:
            dep = _dep_time(cl.employees, slot, olat, olng, buf_min, traf_buf)
            demands.append(TripDemand(
                demand_id            = nid("login"),
                trip_type            = "login",
                target_time          = slot,
                departure_time       = dep,
                employees            = cl.employees,
                cluster_center       = (cl.centroid_lat, cl.centroid_lng),
                zone                 = cl.zone,
                priority             = 2 if cl.has_vip else 1,
                estimated_distance_km= round(_hav(cl.centroid_lat, cl.centroid_lng, olat, olng)/1000, 2),
                cluster_radius_km    = cl.radius_km,
                is_outlier           = cl.is_outlier,
            ))

    # ── LOGOUT demands ────────────────────────────────────────────────────────
    logout_df = df[df["logout_time"].str.len() >= 4]
    for slot, group in _by_slot(logout_df, "logout_time", slot_min).items():
        emps = group.to_dict(orient="records")
        clusters = _geo_cluster(emps, max_per, eps_km)
        for cl in clusters:
            demands.append(TripDemand(
                demand_id            = nid("logout"),
                trip_type            = "logout",
                target_time          = slot,
                departure_time       = slot,
                employees            = cl.employees,
                cluster_center       = (cl.centroid_lat, cl.centroid_lng),
                zone                 = cl.zone,
                priority             = 2 if cl.has_vip else 1,
                estimated_distance_km= round(_hav(cl.centroid_lat, cl.centroid_lng, olat, olng)/1000, 2),
                cluster_radius_km    = cl.radius_km,
                is_outlier           = cl.is_outlier,
            ))

    demands.sort(key=lambda d: _t2m(d.departure_time))
    logger.info("Demand timeline: %d demands (%d login / %d logout) via DBSCAN clustering",
                len(demands), sum(1 for d in demands if d.trip_type=="login"),
                sum(1 for d in demands if d.trip_type=="logout"))
    return demands


def get_demand_summary(demands: List[TripDemand]) -> Dict:
    login  = [d for d in demands if d.trip_type=="login"]
    logout = [d for d in demands if d.trip_type=="logout"]
    slot_c: Dict[str,int] = {}
    for d in demands:
        h = d.departure_time[:2]+":00"
        slot_c[h] = slot_c.get(h,0) + d.count
    peak = max(slot_c, key=slot_c.get) if slot_c else "N/A"
    return {
        "total_demands":          len(demands),
        "login_demands":          len(login),
        "logout_demands":         len(logout),
        "total_login_employees":  sum(d.count for d in login),
        "total_logout_employees": sum(d.count for d in logout),
        "unique_time_slots":      len(set(d.target_time for d in demands)),
        "peak_hour":              peak,
        "peak_hour_employees":    slot_c.get(peak, 0),
        "earliest_demand":        demands[0].departure_time if demands else "N/A",
        "latest_demand":          demands[-1].departure_time if demands else "N/A",
        "clustering":             "DBSCAN (Haversine, no API calls)",
        "outlier_demands":        sum(1 for d in demands if d.is_outlier),
    }


# ── Helpers ────────────────────────────────────────────────────────────────────

def _geo_cluster(employees, max_per, eps_km):
    from services.clustering_v8 import dbscan_cluster
    return dbscan_cluster(employees, eps_km=eps_km, max_per_cluster=max_per)


def _by_slot(df, col, slot_min):
    slots = {}
    for _, row in df.iterrows():
        t = str(row[col]).strip()
        if len(t) < 4: continue
        s = _round_slot(t, slot_min)
        slots.setdefault(s, []).append(row)
    return {k: pd.DataFrame(v) for k, v in slots.items()}


def _round_slot(t, slot_min):
    try:
        h, m = map(int, t.split(":")[:2])
        total = h*60+m; r=(total//slot_min)*slot_min
        rh, rm = divmod(r%(24*60), 60)
        return f"{rh:02d}:{rm:02d}"
    except: return t


def _dep_time(emps, target, olat, olng, buf, traf):
    tdt = _pt(target)
    if not tdt: return target
    max_d = max((_hav(e.get("latitude",0), e.get("longitude",0), olat, olng) for e in emps), default=0)
    tm = (max_d/1000/28)*60*(1+traf) + len(emps)*2 + buf
    return (tdt - timedelta(minutes=int(tm))).strftime("%H:%M")


def _hav(lat1, lon1, lat2, lon2):
    R=6_371_000; p1,p2=math.radians(lat1),math.radians(lat2)
    dp,dl=math.radians(lat2-lat1),math.radians(lon2-lon1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R*2*math.atan2(math.sqrt(a),math.sqrt(1-a))


def _pt(t):
    for fmt in ("%H:%M","%H:%M:%S"):
        try: return datetime.strptime(str(t).strip(), fmt)
        except: pass
    return None


def _t2m(t):
    try: h,m=map(int,str(t).strip().split(":")[:2]); return h*60+m
    except: return 0
