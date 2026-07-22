"""
Vybe Cabs Intelligence Engine
==============================
This is the "ops manager brain" — analyses employee data and tells you
exactly what you need before scheduling anything.

Outputs:
1. Vehicle requirement report — how many of each type you need
2. Hotspot zone analysis — where drivers should be stationed
3. Shift demand heatmap — which hours are busiest
4. Gap analysis — what you have vs what you need
5. Recommendations — actionable advice in plain English
6. Women safety assessment — escort requirements upfront
7. Fleet sufficiency check — will current fleet cover demand
"""

import math
import logging
from typing import Any, Dict, List, Optional, Tuple
from collections import defaultdict
import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

# Bangalore zone reference (for zone naming when zone column missing)
ZONE_GRID = [
    ("Whitefield",       12.9698, 77.7500),
    ("Marathahalli",     12.9591, 77.7009),
    ("HSR Layout",       12.9116, 77.6389),
    ("Koramangala",      12.9352, 77.6245),
    ("Indiranagar",      12.9784, 77.6408),
    ("BTM Layout",       12.9166, 77.6101),
    ("Electronic City",  12.8450, 77.6600),
    ("Hebbal",           13.0350, 77.5970),
    ("Jayanagar",        12.9250, 77.5938),
    ("JP Nagar",         12.9063, 77.5850),
    ("Bannerghatta",     12.8892, 77.5973),
    ("Yelahanka",        13.1005, 77.5963),
    ("Rajajinagar",      12.9900, 77.5550),
    ("Malleshwaram",     13.0035, 77.5710),
    ("Basavanagudi",     12.9422, 77.5741),
    ("Vijayanagar",      12.9715, 77.5350),
    ("KR Puram",         13.0050, 77.6950),
    ("Nagavara",         13.0340, 77.6236),
    ("Banaswadi",        13.0100, 77.6570),
    ("Sarjapur Road",    12.9000, 77.6800),
]

VEHICLE_CAPACITY = {
    "dzire":   {"cost": 4, "comfort": 3, "category": "sedan"},
    "wagonr":  {"cost": 4, "comfort": 3, "category": "sedan"},
    "swift":   {"cost": 4, "comfort": 3, "category": "sedan"},
    "ertiga":  {"cost": 6, "comfort": 5, "category": "suv"},
    "innova":  {"cost": 7, "comfort": 6, "category": "suv"},
    "crysta":  {"cost": 7, "comfort": 6, "category": "suv"},
    "tempo":   {"cost": 12,"comfort": 10,"category": "tempo"},
    "minibus": {"cost": 19,"comfort": 16,"category": "bus"},
}


class IntelligenceEngine:
    """
    Analyses employee + fleet data and generates an ops manager report.
    Call analyse() to get the full picture before scheduling.
    """

    def __init__(self, office_lat: float, office_lng: float, company_name: str = "Company"):
        self.office_lat   = office_lat
        self.office_lng   = office_lng
        self.company_name = company_name

    def analyse(
        self,
        employees_df: pd.DataFrame,
        fleet_df: pd.DataFrame = None,
        escorts_df: pd.DataFrame = None,
        company_config=None,
    ) -> Dict[str, Any]:
        """
        Full intelligence report. Returns everything an ops manager needs to know
        before assigning a single vehicle.
        """
        logger.info("Running intelligence analysis for %s (%d employees)", self.company_name, len(employees_df))

        df = self._prep_employees(employees_df)

        report = {
            "company":             self.company_name,
            "office":              {"name": self.company_name, "latitude": self.office_lat, "longitude": self.office_lng},
            "total_employees":     len(df),
            "shift_analysis":      self._shift_analysis(df),
            "zone_hotspots":       self._zone_hotspots(df),
            "vehicle_requirements":self._vehicle_requirements(df, company_config),
            "fleet_gap":           self._fleet_gap(df, fleet_df, company_config),
            "driver_positioning":  self._driver_positioning(df, fleet_df),
            "women_safety":        self._women_safety_assessment(df, escorts_df),
            "peak_analysis":       self._peak_analysis(df),
            "recommendations":     [],
            "warnings":            [],
        }

        # Generate plain-English recommendations
        report["recommendations"] = self._generate_recommendations(report, df, fleet_df, company_config)
        report["warnings"]        = self._generate_warnings(report, df, fleet_df)
        report["summary"]         = self._executive_summary(report)

        logger.info("Analysis complete: %d recommendations, %d warnings",
                    len(report["recommendations"]), len(report["warnings"]))
        return report

    # -------------------------------------------------------------------------
    # 1. SHIFT ANALYSIS
    # -------------------------------------------------------------------------
    def _shift_analysis(self, df: pd.DataFrame) -> Dict:
        shifts = {}
        for shift, group in df.groupby("shift_time"):
            logout = group["logout_time"].mode()[0] if "logout_time" in group.columns and group["logout_time"].notna().any() else "N/A"
            female_count = (group["gender"] == "female").sum()
            male_count   = len(group) - female_count
            is_night     = self._is_night(str(shift))
            is_early     = self._is_early(str(shift))

            # Vehicles needed for this shift
            avg_cap  = 4  # conservative sedan capacity
            vehicles_needed = math.ceil(len(group) / avg_cap)

            shifts[str(shift)] = {
                "login_time":       str(shift),
                "logout_time":      str(logout),
                "employee_count":   len(group),
                "female_count":     int(female_count),
                "male_count":       int(male_count),
                "female_pct":       round(female_count / len(group) * 100, 1),
                "is_night_shift":   is_night,
                "is_early_morning": is_early,
                "vehicles_needed":  vehicles_needed,
                "escorts_needed":   self._escorts_for_shift(group, is_night),
                "vip_count":        int(group.get("is_vip", pd.Series([0]*len(group))).sum()),
                "zones_covered":    group["zone"].nunique() if "zone" in group.columns else 0,
            }

        # Sort by employee count descending
        sorted_shifts = dict(sorted(shifts.items(), key=lambda x: x[1]["employee_count"], reverse=True))

        return {
            "unique_shifts":       len(shifts),
            "total_login_slots":   len(shifts),
            "busiest_shift":       max(shifts, key=lambda k: shifts[k]["employee_count"]) if shifts else "N/A",
            "busiest_count":       max(s["employee_count"] for s in shifts.values()) if shifts else 0,
            "night_shifts":        sum(1 for s in shifts.values() if s["is_night_shift"]),
            "early_morning_shifts":sum(1 for s in shifts.values() if s["is_early_morning"]),
            "total_escorts_needed":sum(s["escorts_needed"] for s in shifts.values()),
            "shifts":              sorted_shifts,
        }

    # -------------------------------------------------------------------------
    # 2. ZONE HOTSPOT ANALYSIS
    # -------------------------------------------------------------------------
    def _zone_hotspots(self, df: pd.DataFrame) -> Dict:
        if "zone" not in df.columns:
            df = self._assign_zones(df)

        zone_stats = []
        for zone, group in df.groupby("zone"):
            center_lat = group["latitude"].mean()
            center_lng = group["longitude"].mean()
            dist_to_office = self._haversine(center_lat, center_lng, self.office_lat, self.office_lng) / 1000
            female_count = (group["gender"] == "female").sum()
            shifts = group["shift_time"].nunique()

            zone_stats.append({
                "zone":             str(zone),
                "employee_count":   len(group),
                "female_count":     int(female_count),
                "female_pct":       round(female_count / len(group) * 100, 1),
                "center_lat":       round(float(center_lat), 4),
                "center_lng":       round(float(center_lng), 4),
                "distance_to_office_km": round(dist_to_office, 1),
                "unique_shifts":    int(shifts),
                "vehicles_needed":  math.ceil(len(group) / 5),
                "is_hotspot":       len(group) >= 20,
                "recommended_drivers": max(1, math.ceil(len(group) / 25)),
                "priority":         "HIGH" if len(group) >= 30 else "MEDIUM" if len(group) >= 15 else "LOW",
            })

        zone_stats.sort(key=lambda z: z["employee_count"], reverse=True)
        hotspots = [z for z in zone_stats if z["is_hotspot"]]

        return {
            "total_zones":     len(zone_stats),
            "hotspot_zones":   len(hotspots),
            "zones":           zone_stats,
            "top_3_zones":     [z["zone"] for z in zone_stats[:3]],
            "coverage_radius_km": round(max((z["distance_to_office_km"] for z in zone_stats), default=0), 1),
        }

    # -------------------------------------------------------------------------
    # 3. VEHICLE REQUIREMENTS
    # -------------------------------------------------------------------------
    def _vehicle_requirements(self, df: pd.DataFrame, config=None) -> Dict:
        capacity_mode = config.vehicle.capacity_mode if config else "cost"
        allowed_types = None
        if config and hasattr(config, "allowed_vehicle_types"):
            allowed_types = config.allowed_vehicle_types

        # Per shift vehicle need
        shift_needs = {}
        total_vehicles_needed = 0
        peak_simultaneous = 0

        for shift, group in df.groupby("shift_time"):
            n = len(group)
            female = (group["gender"] == "female").sum()
            is_night = self._is_night(str(shift))

            # If night + women → escort seat reservation
            effective_cap = 4  # base sedan
            if is_night and female > 0 and (config.safety.escort_seat_reserved if config else True):
                effective_cap = 3  # one seat for escort

            trips_needed = math.ceil(n / effective_cap)
            shift_needs[str(shift)] = trips_needed
            total_vehicles_needed  += trips_needed
            if trips_needed > peak_simultaneous:
                peak_simultaneous = trips_needed

        # Breakdown by vehicle type recommendation
        total_emp = len(df)
        female_pct = (df["gender"] == "female").mean()
        night_emp  = sum(1 for _, r in df.iterrows() if self._is_night(str(r.get("shift_time",""))))

        # Recommend mix
        sedan_pct  = 0.35
        suv_pct    = 0.45
        tempo_pct  = 0.20

        total_needed = math.ceil(total_vehicles_needed * 0.6)  # 60% because vehicles do multiple trips

        return {
            "total_vehicles_minimum":    total_needed,
            "peak_simultaneous_vehicles":peak_simultaneous,
            "recommended_mix": {
                "sedan":  math.ceil(total_needed * sedan_pct),
                "suv":    math.ceil(total_needed * suv_pct),
                "tempo":  math.ceil(total_needed * tempo_pct),
            },
            "per_shift_vehicles":  shift_needs,
            "capacity_mode_used":  capacity_mode,
            "night_shift_employees": night_emp,
            "female_percentage":   round(female_pct * 100, 1),
            "escort_seat_impact":  "Yes — capacity reduced by 1 for night shifts with women" if female_pct > 0 else "No",
        }

    # -------------------------------------------------------------------------
    # 4. FLEET GAP ANALYSIS
    # -------------------------------------------------------------------------
    def _fleet_gap(self, df: pd.DataFrame, fleet_df: pd.DataFrame, config=None) -> Dict:
        if fleet_df is None:
            return {"status": "no_fleet_data", "message": "Upload fleet CSV to see gap analysis"}

        capacity_mode = config.vehicle.capacity_mode if config else "cost"
        avail = fleet_df[fleet_df.get("status", "available").astype(str).str.lower() == "available"] \
            if "status" in fleet_df.columns else fleet_df

        # Count by type
        fleet_by_type = {}
        total_capacity = 0
        for _, row in avail.iterrows():
            vtype = str(row.get("vehicle_type","unknown")).strip().lower()
            cap   = VEHICLE_CAPACITY.get(vtype, {}).get(capacity_mode, 4)
            cat   = VEHICLE_CAPACITY.get(vtype, {}).get("category", "unknown")
            fleet_by_type.setdefault(vtype, {"count":0,"capacity":0,"category":cat})
            fleet_by_type[vtype]["count"]    += 1
            fleet_by_type[vtype]["capacity"] += cap
            total_capacity += cap

        needed = self._vehicle_requirements(df, config)
        min_needed = needed["total_vehicles_minimum"]
        shortfall  = max(0, min_needed - len(avail))

        # Type-level gaps
        rec_mix = needed["recommended_mix"]
        sedan_have  = sum(v["count"] for t,v in fleet_by_type.items() if v["category"]=="sedan")
        suv_have    = sum(v["count"] for t,v in fleet_by_type.items() if v["category"]=="suv")
        tempo_have  = sum(v["count"] for t,v in fleet_by_type.items() if v["category"]=="tempo")

        return {
            "fleet_available":     len(avail),
            "fleet_total":         len(fleet_df),
            "fleet_unavailable":   len(fleet_df) - len(avail),
            "total_seat_capacity": total_capacity,
            "total_employees":     len(df),
            "capacity_sufficient": total_capacity >= len(df),
            "vehicles_minimum_needed": min_needed,
            "vehicle_shortfall":   shortfall,
            "surplus_vehicles":    max(0, len(avail) - min_needed),
            "status":              "sufficient" if shortfall == 0 else "shortfall",
            "fleet_by_type":       fleet_by_type,
            "type_gaps": {
                "sedan":  {"have": sedan_have, "need": rec_mix.get("sedan",0), "gap": max(0, rec_mix.get("sedan",0) - sedan_have)},
                "suv":    {"have": suv_have,   "need": rec_mix.get("suv",0),   "gap": max(0, rec_mix.get("suv",0)   - suv_have)},
                "tempo":  {"have": tempo_have, "need": rec_mix.get("tempo",0), "gap": max(0, rec_mix.get("tempo",0) - tempo_have)},
            },
        }

    # -------------------------------------------------------------------------
    # 5. DRIVER POSITIONING RECOMMENDATIONS
    # -------------------------------------------------------------------------
    def _driver_positioning(self, df: pd.DataFrame, fleet_df: pd.DataFrame) -> Dict:
        if "zone" not in df.columns:
            df = self._assign_zones(df)

        # Employee density per zone
        zone_emp = df.groupby("zone").size().to_dict()

        # Driver homes per zone
        driver_zones = {}
        if fleet_df is not None and "home_zone" in fleet_df.columns:
            avail = fleet_df[fleet_df.get("status","available").astype(str).str.lower()=="available"] \
                if "status" in fleet_df.columns else fleet_df
            driver_zones = avail.groupby("home_zone").size().to_dict()

        recommendations = []
        coverage_gaps   = []

        for zone, emp_count in sorted(zone_emp.items(), key=lambda x: x[1], reverse=True):
            drivers_here  = driver_zones.get(zone, 0)
            drivers_needed = max(1, math.ceil(emp_count / 20))
            gap = drivers_needed - drivers_here

            rec = {
                "zone":            zone,
                "employees":       emp_count,
                "drivers_present": drivers_here,
                "drivers_needed":  drivers_needed,
                "gap":             gap,
                "status":          "good" if gap <= 0 else "understaffed",
                "action":          f"Add {gap} driver(s) to {zone}" if gap > 0 else f"Well covered ({drivers_here} drivers)",
            }

            if gap > 0:
                coverage_gaps.append(rec)
            recommendations.append(rec)

        # Zones with NO drivers at all but many employees
        critical_zones = [r for r in recommendations if r["drivers_present"] == 0 and r["employees"] >= 15]

        return {
            "total_zones_analysed":   len(recommendations),
            "zones_understaffed":     len(coverage_gaps),
            "critical_zones":         critical_zones,
            "positioning_recs":       recommendations[:15],  # top 15 zones
            "total_drivers_available":sum(driver_zones.values()) if driver_zones else 0,
        }

    # -------------------------------------------------------------------------
    # 6. WOMEN SAFETY ASSESSMENT
    # -------------------------------------------------------------------------
    def _women_safety_assessment(self, df: pd.DataFrame, escorts_df: pd.DataFrame) -> Dict:
        female_df  = df[df["gender"] == "female"]
        total_female = len(female_df)
        total_male   = len(df) - total_female

        # Night shift women
        night_female = sum(1 for _, r in female_df.iterrows() if self._is_night(str(r.get("shift_time",""))))
        late_female  = sum(1 for _, r in female_df.iterrows() if self._is_late_night(str(r.get("shift_time",""))))
        early_female = sum(1 for _, r in female_df.iterrows() if self._is_early(str(r.get("shift_time",""))))

        # Escort estimate
        escorts_needed = math.ceil(night_female / 4)  # ~1 escort per 4 night women
        escorts_available = len(escorts_df) if escorts_df is not None else 0

        # Per shift risk
        high_risk_shifts = []
        for shift, group in df.groupby("shift_time"):
            f = (group["gender"] == "female").sum()
            m = len(group) - f
            if f > 0 and self._is_night(str(shift)):
                risk = "CRITICAL" if self._is_late_night(str(shift)) and f > m else "HIGH" if f >= m else "MEDIUM"
                high_risk_shifts.append({
                    "shift": str(shift),
                    "female": int(f),
                    "male":   int(m),
                    "risk":   risk,
                    "escorts_needed": math.ceil(f / 4),
                })

        high_risk_shifts.sort(key=lambda x: x["female"], reverse=True)

        return {
            "total_female":          total_female,
            "total_male":            total_male,
            "female_percentage":     round(total_female / len(df) * 100, 1),
            "night_shift_women":     night_female,
            "late_night_women":      late_female,
            "early_morning_women":   early_female,
            "escorts_needed_total":  escorts_needed,
            "escorts_available":     escorts_available,
            "escort_shortfall":      max(0, escorts_needed - escorts_available),
            "escort_sufficient":     escorts_available >= escorts_needed,
            "high_risk_shifts":      high_risk_shifts[:10],
            "safety_rating":         "CRITICAL" if escorts_available < escorts_needed * 0.5 else
                                     "WARNING"  if escorts_available < escorts_needed else "ADEQUATE",
        }

    # -------------------------------------------------------------------------
    # 7. PEAK ANALYSIS
    # -------------------------------------------------------------------------
    def _peak_analysis(self, df: pd.DataFrame) -> Dict:
        by_hour: Dict[int, Dict] = {}
        for _, row in df.iterrows():
            try:
                h = int(str(row.get("shift_time","0")).split(":")[0])
            except: h = 0
            by_hour.setdefault(h, {"login":0,"logout":0,"female":0})
            by_hour[h]["login"] += 1
            if "logout_time" in df.columns:
                try: lh = int(str(row.get("logout_time","0")).split(":")[0])
                except: lh = 0
                by_hour.setdefault(lh, {"login":0,"logout":0,"female":0})
                by_hour[lh]["logout"] += 1
            if row.get("gender","") == "female":
                by_hour[h]["female"] += 1

        peak_login_hour  = max(by_hour, key=lambda h: by_hour[h]["login"])  if by_hour else 0
        peak_logout_hour = max(by_hour, key=lambda h: by_hour[h]["logout"]) if by_hour else 0

        hourly = []
        for h in range(24):
            d = by_hour.get(h, {"login":0,"logout":0,"female":0})
            hourly.append({
                "hour":        f"{h:02d}:00",
                "login":       d["login"],
                "logout":      d["logout"],
                "total":       d["login"] + d["logout"],
                "female":      d["female"],
                "is_peak":     h == peak_login_hour,
                "is_night":    h >= 18 or h < 6,
            })

        return {
            "peak_login_hour":    f"{peak_login_hour:02d}:00",
            "peak_login_count":   by_hour.get(peak_login_hour,{}).get("login",0),
            "peak_logout_hour":   f"{peak_logout_hour:02d}:00",
            "peak_logout_count":  by_hour.get(peak_logout_hour,{}).get("logout",0),
            "quiet_hours":        [f"{h:02d}:00" for h in range(24) if by_hour.get(h,{}).get("login",0)==0],
            "hourly":             hourly,
        }

    # -------------------------------------------------------------------------
    # 8. RECOMMENDATIONS (plain English — like how you'd think)
    # -------------------------------------------------------------------------
    def _generate_recommendations(self, report, df, fleet_df, config) -> List[str]:
        recs = []
        vr   = report["vehicle_requirements"]
        fg   = report["fleet_gap"]
        ws   = report["women_safety"]
        zh   = report["zone_hotspots"]
        sa   = report["shift_analysis"]
        dp   = report["driver_positioning"]
        pa   = report["peak_analysis"]

        # Vehicle count
        if isinstance(fg, dict) and fg.get("vehicle_shortfall", 0) > 0:
            recs.append(f"You need {fg['vehicle_shortfall']} more vehicles to fully cover demand. Current fleet: {fg['fleet_available']}, minimum needed: {fg['vehicles_minimum_needed']}.")

        # Fleet mix
        if isinstance(fg, dict) and "type_gaps" in fg:
            for vtype, gap_info in fg["type_gaps"].items():
                if gap_info["gap"] > 0:
                    recs.append(f"Add {gap_info['gap']} more {vtype.upper()} vehicles. Currently have {gap_info['have']}, need {gap_info['need']} for optimal service.")

        # Peak hour
        recs.append(f"Peak demand is at {pa['peak_login_hour']} with {pa['peak_login_count']} employees logging in. Ensure maximum vehicles are available from {int(pa['peak_login_hour'][:2])-1:02d}:00 onwards.")

        # Night shift
        if sa.get("night_shifts", 0) > 0:
            recs.append(f"You have {sa['night_shifts']} night shifts. All night vehicles need women safety checks before deployment.")

        # Hotspot zones
        top_zones = zh.get("top_3_zones", [])
        if top_zones:
            recs.append(f"Top employee zones: {', '.join(top_zones)}. Station dedicated drivers in these areas to reduce dead km.")

        # Driver positioning
        critical = dp.get("critical_zones", [])
        if critical:
            zone_names = [z["zone"] for z in critical[:3]]
            recs.append(f"CRITICAL: No drivers stationed in {', '.join(zone_names)} but these zones have significant employee density. Assign drivers here to reduce dead km.")

        # Escort
        if ws.get("escort_shortfall", 0) > 0:
            recs.append(f"Escort shortage: You need {ws['escorts_needed_total']} escorts for night shifts but only have {ws['escorts_available']}. Arrange {ws['escort_shortfall']} more escorts before scheduling night duties.")

        # Women heavy shifts
        heavy_female = [s for s in ws.get("high_risk_shifts", []) if s["risk"] == "CRITICAL"]
        if heavy_female:
            recs.append(f"Shift {heavy_female[0]['shift']} has {heavy_female[0]['female']} women with only {heavy_female[0]['male']} men — CRITICAL safety flag. Ensure escorts are ready.")

        # Utilization
        recs.append(f"With {vr.get('total_vehicles_minimum',0)} vehicles and 24-hr operations, target 5-7 trips per vehicle per shift to hit 70%+ utilization.")

        return recs

    def _generate_warnings(self, report, df, fleet_df) -> List[str]:
        warnings = []
        fg = report["fleet_gap"]
        ws = report["women_safety"]

        if isinstance(fg, dict):
            if not fg.get("capacity_sufficient"):
                warnings.append(f"CAPACITY WARNING: Fleet seats ({fg.get('total_seat_capacity',0)}) less than total employees ({fg.get('total_employees',0)}). Some employees will be unserved.")
            if fg.get("fleet_unavailable", 0) > 20:
                warnings.append(f"{fg['fleet_unavailable']} vehicles are under maintenance/reserved. Check if they can be made available.")

        if ws.get("safety_rating") == "CRITICAL":
            warnings.append(f"SAFETY CRITICAL: Escort coverage is below 50% of requirement. Do not schedule night duties until escorts are arranged.")

        if ws.get("late_night_women", 0) > 0:
            warnings.append(f"{ws['late_night_women']} women have late-night shifts (after 22:00). These routes need escort + senior driver assignment.")

        return warnings

    # -------------------------------------------------------------------------
    # 9. EXECUTIVE SUMMARY
    # -------------------------------------------------------------------------
    def _executive_summary(self, report) -> Dict:
        fg = report["fleet_gap"]
        ws = report["women_safety"]
        sa = report["shift_analysis"]
        vr = report["vehicle_requirements"]
        zh = report["zone_hotspots"]

        return {
            "total_employees":     report["total_employees"],
            "unique_shifts":       sa.get("unique_shifts", 0),
            "peak_shift":          sa.get("busiest_shift", "N/A"),
            "peak_employees":      sa.get("busiest_count", 0),
            "vehicles_minimum":    vr.get("total_vehicles_minimum", 0),
            "vehicles_available":  fg.get("fleet_available", 0) if isinstance(fg, dict) else 0,
            "fleet_status":        fg.get("status", "unknown") if isinstance(fg, dict) else "no_data",
            "top_zones":           zh.get("top_3_zones", []),
            "total_female":        ws.get("total_female", 0),
            "escorts_needed":      ws.get("escorts_needed_total", 0),
            "escorts_available":   ws.get("escorts_available", 0),
            "safety_rating":       ws.get("safety_rating", "UNKNOWN"),
            "recommendations_count": len(report.get("recommendations", [])),
            "warnings_count":        len(report.get("warnings", [])),
        }

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------
    def _prep_employees(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df["shift_time"] = df["shift_time"].astype(str).str.strip()
        df["gender"]     = df.get("gender", pd.Series(["unknown"]*len(df))).astype(str).str.strip().str.lower()
        if "zone" not in df.columns:
            df = self._assign_zones(df)
        return df

    def _assign_zones(self, df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        def nearest_zone(lat, lng):
            best, best_d = ZONE_GRID[0][0], float("inf")
            for name, zlat, zlng in ZONE_GRID:
                d = self._haversine(lat, lng, zlat, zlng)
                if d < best_d:
                    best, best_d = name, d
            return best
        df["zone"] = df.apply(lambda r: nearest_zone(r["latitude"], r["longitude"]), axis=1)
        return df

    def _escorts_for_shift(self, group: pd.DataFrame, is_night: bool) -> int:
        if not is_night: return 0
        female = (group["gender"] == "female").sum()
        if female == 0: return 0
        return max(1, math.ceil(female / 4))

    def _haversine(self, lat1, lon1, lat2, lon2) -> float:
        R = 6_371_000
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dp = math.radians(lat2 - lat1); dl = math.radians(lon2 - lon1)
        a = math.sin(dp/2)**2 + math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
        return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

    def _is_night(self, t: str) -> bool:
        try: h = int(t.split(":")[0]); return h >= 18 or h < 6
        except: return False

    def _is_late_night(self, t: str) -> bool:
        try: h = int(t.split(":")[0]); return h >= 22 or h < 6
        except: return False

    def _is_early(self, t: str) -> bool:
        try: h = int(t.split(":")[0]); return 0 <= h < 6
        except: return False
