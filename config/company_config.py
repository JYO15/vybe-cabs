
from dataclasses import dataclass, field
from typing import Dict, List, Optional
import json, os

@dataclass
class OfficeLocation:
    name: str; latitude: float; longitude: float
    address: str = ""; geofence_radius_m: float = 200.0

@dataclass
class ShiftConfig:
    slot_interval_minutes: int = 30; shift_duration_hours: float = 12.0
    max_shift_hours: float = 15.0; min_shift_hours: float = 8.0
    buffer_minutes: int = 10; traffic_buffer_pct: float = 0.20

@dataclass
class VehicleRules:
    max_dead_km_per_shift: float = 13.0; max_dead_km_per_trip: float = 13.0
    target_utilization_pct: float = 70.0; min_idle_between_trips_min: int = 5
    max_idle_between_trips_min: int = 45; max_trips_per_shift: int = 8
    capacity_mode: str = "cost"

@dataclass
class SafetyRules:
    enforce_women_safety: bool = True; night_start_hour: int = 18
    night_end_hour: int = 6; late_night_hour: int = 22
    woman_cannot_be_last_drop: bool = True; escort_for_single_woman: bool = True
    escort_for_all_women: bool = True; escort_for_late_night: bool = True
    escort_seat_reserved: bool = True; early_morning_reorder: bool = True

@dataclass
class CostConfig:
    rates_per_km: Dict[str, float] = field(default_factory=lambda: {
        "dzire":14.0,"wagonr":14.0,"swift":14.0,"ertiga":18.0,
        "innova":22.0,"crysta":24.0,"tempo":28.0,"minibus":35.0,"default":16.0})
    escort_cost_per_duty: float = 500.0; escort_return_per_km: float = 15.0
    overtime_threshold_min: int = 15; overtime_multiplier: float = 1.5; currency: str = "INR"

@dataclass
class SchedulerConfig:
    algorithm: str = "greedy_chain"; max_employees_per_trip: int = 6
    min_employees_per_trip: int = 1; max_detour_pct: float = 30.0
    prioritize_vip: bool = True; time_slot_minutes: int = 30
    vehicle_preference: str = "all"; sla_window_minutes: int = 10; sla_priority: str = "balanced"

@dataclass
class CompanyConfig:
    company_id: str; company_name: str; industry: str = "IT"
    offices: List[OfficeLocation] = field(default_factory=list)
    shift: ShiftConfig = field(default_factory=ShiftConfig)
    vehicle: VehicleRules = field(default_factory=VehicleRules)
    safety: SafetyRules = field(default_factory=SafetyRules)
    cost: CostConfig = field(default_factory=CostConfig)
    scheduler: SchedulerConfig = field(default_factory=SchedulerConfig)
    active: bool = True; timezone: str = "Asia/Kolkata"; google_maps_api_key: str = ""

    def primary_office(self):
        return self.offices[0] if self.offices else OfficeLocation("Default",12.9716,77.5946)

    def to_dict(self):
        def _c(obj):
            if hasattr(obj,"__dict__"): return {k:_c(v) for k,v in obj.__dict__.items()}
            if isinstance(obj,list): return [_c(i) for i in obj]
            if isinstance(obj,dict): return {k:_c(v) for k,v in obj.items()}
            return obj
        return _c(self)

    @classmethod
    def from_dict(cls, d):
        d=dict(d); offices=[OfficeLocation(**o) for o in d.pop("offices",[])]
        shift=ShiftConfig(**d.pop("shift",{})); vehicle=VehicleRules(**d.pop("vehicle",{}))
        safety=SafetyRules(**d.pop("safety",{}))
        cd=d.pop("cost",{}); cd.setdefault("rates_per_km",{})
        cost=CostConfig(**cd); sched=SchedulerConfig(**d.pop("scheduler",{}))
        d.pop("notifications",None)
        ok={k:v for k,v in d.items() if k in cls.__dataclass_fields__}
        return cls(offices=offices,shift=shift,vehicle=vehicle,safety=safety,cost=cost,scheduler=sched,**ok)

    def save(self,path):
        os.makedirs(os.path.dirname(path),exist_ok=True)
        with open(path,"w") as f: json.dump(self.to_dict(),f,indent=2)

    @classmethod
    def load(cls,path):
        with open(path) as f: return cls.from_dict(json.load(f))

def make_company(cid,name,olat,olng,industry="IT",office_name="Head Office",**kw):
    cfg=CompanyConfig(company_id=cid,company_name=name,industry=industry,
        offices=[OfficeLocation(office_name,olat,olng)],
        shift=ShiftConfig(slot_interval_minutes=30,shift_duration_hours=12,buffer_minutes=10,traffic_buffer_pct=0.25),
        vehicle=VehicleRules(max_dead_km_per_shift=13,max_dead_km_per_trip=13,target_utilization_pct=70,max_trips_per_shift=8),
        safety=SafetyRules(enforce_women_safety=True,night_start_hour=18,escort_for_single_woman=True),
        scheduler=SchedulerConfig(algorithm="greedy_chain",max_employees_per_trip=6,time_slot_minutes=30))
    for k,v in kw.items(): setattr(cfg,k,v)
    return cfg
