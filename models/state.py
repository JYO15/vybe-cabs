
from typing import Any,Dict,List,Optional
from pydantic import BaseModel
import uuid,csv,os
from datetime import datetime,timezone

class GenerateRoutesResponse(BaseModel):
    routes_generated:int; duties_created:int; escort_duties_created:int
    safety_triggers:int; constraint_violations:int; message:str

class ScheduleResponse(BaseModel):
    company_id:str; vehicles_active:int; total_trips:int
    total_employees_served:int; unassigned_demands:int
    avg_utilization_pct:float; total_dead_km:float
    total_cost_inr:float; efficiency_rating:str; message:str

class NoShowRequest(BaseModel):
    route_id:str; employee_id:str

class CompanyRegisterRequest(BaseModel):
    company_id:str; company_name:str; industry:str="IT"
    office_name:str="Head Office"; office_latitude:float; office_longitude:float
    office_address:str=""; max_dead_km:float=13.0; max_trips_per_shift:int=8
    time_slot_minutes:int=30; capacity_mode:str="cost"

class AuditLog:
    def __init__(self): self._records=[]
    def log(self,event,**kw): self._records.append({"audit_id":str(uuid.uuid4()),"event":event,"timestamp_utc":datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),**kw})
    def log_pipeline_run(self,**kw): self.log("pipeline_run",**kw)
    def log_duty(self,duty,route,**kw): self.log("duty_created",duty_id=duty.get("duty_id"),driver_id=duty.get("driver_id"),**kw)
    def log_safety_event(self,route_id,event_type,details,severity="INFO"): self.log("safety_event",route_id=route_id,details=details,severity=severity)
    def log_no_show(self,route_id,employee_id,c): self.log("no_show",route_id=route_id,employee_id=employee_id,updated=c)
    def get_all(self): return list(self._records)
    def export_csv(self,path="data/output/audit_log.csv"):
        os.makedirs(os.path.dirname(path),exist_ok=True)
        if not self._records: return
        fns=sorted(set(k for r in self._records for k in r.keys()))
        with open(path,"w",newline="") as f:
            w=csv.DictWriter(f,fieldnames=fns,extrasaction="ignore"); w.writeheader(); w.writerows(self._records)
    def clear(self): self._records=[]

class AppState:
    def __init__(self):
        self.employees_df=self.fleet_df=self.drivers_df=self.vehicles_df=self.escorts_df=None
        self.routes=[]; self.duties=[]; self.return_routes=[]; self.return_duties=[]
        self.escort_duties=[]; self.safety_triggers=[]; self.joined_duties=[]
        self.cost_summary={}; self.driver_scores={}; self.demand_predictions={}
        self.pipeline_score={}; self.audit=AuditLog(); self.run_id=None
        self.last_preference="all"; self.last_priority="cost"
        self.vehicle_shifts=[]; self.trips=[]; self.demands=[]
        self.unassigned=[]; self.schedule_summary={}
    def reset_routes(self):
        self.routes=[]; self.duties=[]; self.return_routes=[]; self.return_duties=[]
        self.escort_duties=[]; self.safety_triggers=[]; self.joined_duties=[]
        self.cost_summary={}; self.pipeline_score={}; self.demand_predictions={}
        self.vehicle_shifts=[]; self.trips=[]; self.demands=[]
        self.unassigned=[]; self.schedule_summary={}
        self.audit.clear(); self.run_id=None
    @property
    def data_loaded(self): return self.employees_df is not None and (self.fleet_df is not None or self.drivers_df is not None)

state=AppState()
