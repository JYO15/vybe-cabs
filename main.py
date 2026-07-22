"""Vybe Cabs Enterprise v7 — Multi-company trip chain scheduler + Intelligence engine."""
import io, uuid, logging
from typing import List, Dict, Any, Optional
import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile, Query, Body, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from models.state import AppState, ScheduleResponse, CompanyRegisterRequest, GenerateRoutesResponse, NoShowRequest, state
from config.company_config import CompanyConfig, make_company
from services.tenant.tenant_manager import tenant_manager
from services.scheduler.demand_builder import build_demand_timeline, get_demand_summary
from services.scheduler.trip_chainer import TripChainScheduler, get_schedule_summary
from services.scheduler.shift_optimizer import optimize, calculate_metrics
from services.scheduler.duty_generator import build_duties_from_shifts, build_timeline_view
from services.vehicle_config import enrich_fleet, filter_fleet_by_preference, filter_fleet_by_comfort, get_preference_options, VEHICLE_SPECS
from services.safety import apply_safety_rules
from services.escort import assign_escorts
from services.tracking import tracking_manager
from services.notifications import notification_service
from services.events.event_engine import event_engine, EventPriority
from services.ml.driver_scorer import driver_scorer
from services.ml.demand_predictor import demand_predictor
from services.intelligence.engine import IntelligenceEngine
from utils.validators import validate_employees
from utils.export import export_duties_csv, export_routes_csv

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s - %(message)s", datefmt="%H:%M:%S")
logger = logging.getLogger("vybe_cabs")

app = FastAPI(title="Vybe Cabs Enterprise", version="7.0.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

def _csv(u): return pd.read_csv(io.StringIO(u.file.read().decode("utf-8")))

@app.on_event("startup")
async def startup():
    try:
        from database.models import db_manager; db_manager.connect()
        logger.info("Database connected")
    except Exception as e: logger.warning("DB skipped: %s", e)
    logger.info("Vybe Cabs v7 ready — %d companies loaded", len(tenant_manager.list_companies()))

@app.get("/", tags=["health"])
def root():
    return {"status":"ok","version":"7.0.0","companies":len(tenant_manager.list_companies()),"online_drivers":len(tracking_manager.get_online_drivers())}

# ── Company management ────────────────────────────────────────────────────────
@app.post("/companies", tags=["companies"])
def register_company(req: CompanyRegisterRequest):
    cfg = make_company(req.company_id, req.company_name, req.office_latitude, req.office_longitude,
                       industry=req.industry, office_name=req.office_name)
    cfg.vehicle.max_dead_km_per_shift = req.max_dead_km
    cfg.vehicle.max_dead_km_per_trip  = req.max_dead_km
    cfg.vehicle.max_trips_per_shift   = req.max_trips_per_shift
    cfg.scheduler.time_slot_minutes   = req.time_slot_minutes
    cfg.vehicle.capacity_mode         = req.capacity_mode
    if req.office_address: cfg.offices[0].address = req.office_address
    s = tenant_manager.register(cfg)
    return {"message":f"Company {req.company_name} registered","company_id":req.company_id}

@app.get("/companies", tags=["companies"])
def list_companies(): return {"companies": tenant_manager.list_companies()}

@app.get("/companies/{company_id}", tags=["companies"])
def get_company(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"config":s.config.to_dict(),"data_loaded":s.data_loaded,"schedule_ready":bool(s.vehicle_shifts)}

@app.put("/companies/{company_id}", tags=["companies"])
def update_company(company_id: str, updates: dict = Body(...)):
    try: s = tenant_manager.update_config(company_id, updates); return {"message":"Updated","config":s.config.to_dict()}
    except ValueError as e: raise HTTPException(404, str(e))

@app.delete("/companies/{company_id}", tags=["companies"])
def delete_company(company_id: str):
    tenant_manager.delete(company_id); return {"message":f"Company {company_id} deleted"}

@app.get("/companies/{company_id}/stats", tags=["companies"])
def company_stats(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"company_id":company_id,"company_name":s.config.company_name,"data_loaded":s.data_loaded,
            "employees":len(s.employees_df) if s.employees_df is not None else 0,
            "fleet":len(s.fleet_df) if s.fleet_df is not None else 0,
            "schedule_summary":s.schedule_summary}

# ── Vehicle type config per company ──────────────────────────────────────────
@app.put("/companies/{company_id}/vehicle-types", tags=["companies"])
def set_vehicle_types(company_id: str, allowed_types: List[str] = Body(...), preferred_type: str = Body("ertiga"), capacity_mode: str = Body("cost")):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    valid = ["dzire","wagonr","swift","ertiga","innova","crysta","tempo","minibus"]
    invalid = [t for t in allowed_types if t not in valid]
    if invalid: raise HTTPException(422, f"Invalid types: {invalid}")
    s.config.allowed_vehicle_types   = allowed_types
    s.config.preferred_vehicle_type  = preferred_type
    s.config.vehicle.capacity_mode   = capacity_mode
    cats = set()
    for t in allowed_types:
        if t in ("dzire","wagonr","swift"): cats.add("sedan")
        elif t in ("ertiga","innova","crysta"): cats.add("suv")
        elif t=="tempo": cats.add("tempo")
        elif t=="minibus": cats.add("bus")
    pref = "sedan_only" if cats=={"sedan"} else "suv_only" if cats=={"suv"} else "sedan_suv" if cats=={"sedan","suv"} else "suv_tempo" if cats=={"suv","tempo"} else "all"
    s.config.scheduler.vehicle_preference = pref
    return {"message":"Vehicle types updated","allowed_types":allowed_types,"preference_key":pref}

# ── Data upload ───────────────────────────────────────────────────────────────
@app.post("/companies/{company_id}/upload-data", tags=["data"])
async def upload_data(company_id: str, employees: UploadFile = File(...), fleet: UploadFile = File(...)):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404, f"Company {company_id} not found")
    try:
        emp_df = _csv(employees); fleet_df = _csv(fleet)
        validate_employees(emp_df)
        enriched = enrich_fleet(fleet_df, s.config.vehicle.capacity_mode)
        s.employees_df = emp_df; s.fleet_df = enriched
        s.reset_schedule()
        driver_ids = enriched["id"].astype(str).tolist()
        s.driver_scores = driver_scorer.compute_scores(driver_scorer.generate_sample_history(driver_ids, 60))
        demand_predictor.fit(demand_predictor.generate_sample_history(emp_df["shift_time"].astype(str).unique().tolist(), 45))
        logger.info("Company %s: employees=%d fleet=%d", company_id, len(emp_df), len(fleet_df))
        return {"message":"Uploaded","employees":len(emp_df),"fleet_units":len(fleet_df),
                "vehicle_types":enriched["vehicle_type"].unique().tolist(),
                "total_capacity":int(enriched["passenger_capacity"].sum()),
                "gender_data":"gender" in emp_df.columns,"logout_time_data":"logout_time" in emp_df.columns}
    except ValueError as e: raise HTTPException(422, str(e))
    except Exception as e: logger.exception("Upload error"); raise HTTPException(500, str(e))

@app.post("/companies/{company_id}/upload-escorts", tags=["data"])
async def upload_escorts(company_id: str, escorts: UploadFile = File(...)):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    s.escorts_df = _csv(escorts)
    return {"message":"Escorts uploaded","escorts":len(s.escorts_df)}

# ── Intelligence ──────────────────────────────────────────────────────────────
@app.get("/companies/{company_id}/intelligence", tags=["intelligence"])
def get_intelligence(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.data_loaded: raise HTTPException(400, "Upload data first")
    office = s.config.primary_office()
    engine = IntelligenceEngine(office.latitude, office.longitude, s.config.company_name)
    return engine.analyse(s.employees_df, s.fleet_df, s.escorts_df, s.config)

@app.get("/companies/{company_id}/intelligence/summary", tags=["intelligence"])
def get_intelligence_summary(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.data_loaded: raise HTTPException(400, "Upload data first")
    office = s.config.primary_office()
    engine = IntelligenceEngine(office.latitude, office.longitude, s.config.company_name)
    r = engine.analyse(s.employees_df, s.fleet_df, s.escorts_df, s.config)
    return {"summary":r["summary"],"recommendations":r["recommendations"],"warnings":r["warnings"]}

@app.get("/companies/{company_id}/intelligence/hotspots", tags=["intelligence"])
def get_hotspots(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if s.employees_df is None: raise HTTPException(400, "Upload employee data first")
    office = s.config.primary_office()
    engine = IntelligenceEngine(office.latitude, office.longitude, s.config.company_name)
    r = engine.analyse(s.employees_df, s.fleet_df, s.escorts_df, s.config)
    return {"zone_hotspots":r["zone_hotspots"],"driver_positioning":r["driver_positioning"]}

@app.get("/companies/{company_id}/intelligence/vehicle-needs", tags=["intelligence"])
def get_vehicle_needs(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if s.employees_df is None: raise HTTPException(400, "Upload data first")
    office = s.config.primary_office()
    engine = IntelligenceEngine(office.latitude, office.longitude, s.config.company_name)
    r = engine.analyse(s.employees_df, s.fleet_df, s.escorts_df, s.config)
    return {"vehicle_requirements":r["vehicle_requirements"],"fleet_gap":r["fleet_gap"]}

@app.get("/companies/{company_id}/intelligence/safety", tags=["intelligence"])
def get_safety_intel(company_id: str):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if s.employees_df is None: raise HTTPException(400, "Upload data first")
    office = s.config.primary_office()
    engine = IntelligenceEngine(office.latitude, office.longitude, s.config.company_name)
    r = engine.analyse(s.employees_df, s.fleet_df, s.escorts_df, s.config)
    return {"women_safety":r["women_safety"],"shift_analysis":r["shift_analysis"]}

# ── Scheduler ─────────────────────────────────────────────────────────────────
@app.post("/companies/{company_id}/schedule", tags=["scheduler"])
def run_schedule(company_id:str, algorithm:str=Query("greedy_chain"), vehicle_preference:str=Query("all"),
                 priority_mode:str=Query("cost"), sla_priority:str=Query("balanced"),
                 max_dead_km:float=Query(None), max_trips_per_vehicle:int=Query(None),
                 time_slot_minutes:int=Query(None), send_notifications:bool=Query(False)):
    s = tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.data_loaded: raise HTTPException(400, "Upload data first")
    try:
        cfg = s.config
        if max_dead_km is not None: cfg.vehicle.max_dead_km_per_shift=cfg.vehicle.max_dead_km_per_trip=max_dead_km
        if max_trips_per_vehicle is not None: cfg.vehicle.max_trips_per_shift=max_trips_per_vehicle
        if time_slot_minutes is not None: cfg.scheduler.time_slot_minutes=time_slot_minutes
        # Use company's own vehicle preference if set, else use query param
        pref = getattr(cfg,'scheduler',None) and cfg.scheduler.vehicle_preference or vehicle_preference
        if vehicle_preference != "all": pref = vehicle_preference  # explicit override
        cfg.vehicle.capacity_mode = priority_mode; cfg.scheduler.sla_priority = sla_priority
        office = cfg.primary_office()
        demands = build_demand_timeline(s.employees_df, cfg)
        s.demands = demands
        fleet = filter_fleet_by_preference(enrich_fleet(s.fleet_df, priority_mode), pref)
        fleet = filter_fleet_by_comfort(fleet, priority_mode)  # SUVs first in comfort, large first in cost
        scheduler = TripChainScheduler(cfg, fleet, office.latitude, office.longitude)
        vehicle_shifts, unassigned = scheduler.schedule(demands)
        vehicle_shifts, unassigned = optimize(vehicle_shifts, unassigned, cfg, fleet, office.latitude, office.longitude)
        safety_triggers = []
        for vs in vehicle_shifts:
            for trip in vs.trips:
                if trip.escort_required:
                    safety_triggers.append({"route_id":trip.trip_id,"shift_time":trip.shift_time,"reason":f"Night trip — {trip.female_count}F passengers","escort_mandatory":True,"women_count":trip.female_count,"total_passengers":trip.passenger_count,"last_drop_female":trip.stop_sequence[-1].get("is_female") if trip.stop_sequence else False,"stop_sequence":trip.stop_sequence})
        escort_duties = []
        if s.escorts_df is not None and safety_triggers:
            fake_routes = [{"route_id":t["route_id"],"shift_time":t["shift_time"],"stops":t["stop_sequence"],"total_distance_m":0,"driver_id":None,"vehicle_id":None} for t in safety_triggers]
            escort_duties = assign_escorts(safety_triggers, fake_routes, s.escorts_df, {"latitude":office.latitude,"longitude":office.longitude})
        duties   = build_duties_from_shifts(vehicle_shifts, cfg)
        summary  = get_schedule_summary(vehicle_shifts, unassigned)
        metrics  = calculate_metrics(vehicle_shifts)
        s.vehicle_shifts=vehicle_shifts; s.trips=[t for vs in vehicle_shifts for t in vs.trips]
        s.duties=duties; s.unassigned=unassigned; s.safety_triggers=safety_triggers
        s.escort_duties=escort_duties; s.schedule_summary={**summary,"metrics":metrics,"demand_summary":get_demand_summary(demands)}
        s.last_scheduled=__import__("datetime").datetime.utcnow().isoformat()
        logger.info("Company %s scheduled: %d vehicles, %d trips, %d unassigned", company_id, summary["vehicles_active"], summary["total_trips"], summary["unassigned_demands"])
        return ScheduleResponse(company_id=company_id,vehicles_active=summary["vehicles_active"],total_trips=summary["total_trips"],total_employees_served=summary["total_employees_served"],unassigned_demands=summary["unassigned_demands"],avg_utilization_pct=summary["avg_utilization_pct"],total_dead_km=summary["total_dead_km"],total_cost_inr=summary["total_cost_inr"],efficiency_rating=summary["efficiency_rating"],message=f"{summary['vehicles_active']} vehicles · {summary['total_trips']} trips · {summary['avg_utilization_pct']}% util · {pref}")
    except Exception as e: logger.exception("Schedule error"); raise HTTPException(500, str(e))

# ── Output endpoints ──────────────────────────────────────────────────────────
@app.get("/companies/{company_id}/schedule", tags=["output"])
def get_schedule(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"company_id":company_id,"summary":s.schedule_summary,"last_scheduled":getattr(s,"last_scheduled",None)}

@app.get("/companies/{company_id}/schedule/vehicle-shifts", tags=["output"])
def get_vehicle_shifts(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.vehicle_shifts: raise HTTPException(404,"No schedule yet")
    return {"company_id":company_id,"total_vehicles":sum(1 for vs in s.vehicle_shifts if vs.trips),"vehicle_shifts":[{"vehicle_id":vs.vehicle_id,"driver_name":vs.driver_name,"vehicle_type":vs.vehicle_type,"vehicle_number":vs.vehicle_number,"passenger_capacity":vs.passenger_capacity,"shift_start":vs.shift_start,"shift_end":vs.shift_end,"total_trips":vs.total_trips,"utilization_pct":vs.utilization_pct,"total_dead_km":round(vs.total_dead_km,2),"total_road_km":round(vs.total_road_km,2),"idle_min":vs.idle_min,"cost_inr":round(sum(t.cost_inr for t in vs.trips),2),"trips":[{"trip_id":t.trip_id,"trip_number":i+1,"trip_type":t.trip_type,"departure_time":t.departure_time,"arrival_time":t.arrival_time,"passengers":t.passenger_count,"female":t.female_count,"dead_km":round(t.dead_distance_m/1000,2),"road_km":round(t.total_distance_m/1000,2),"duration_min":t.estimated_duration_min,"cost_inr":t.cost_inr,"escort_required":t.escort_required,"is_first_trip":t.is_first_trip,"shift_time":t.shift_time,"stop_sequence":t.stop_sequence} for i,t in enumerate(vs.trips)]} for vs in s.vehicle_shifts if vs.trips]}

@app.get("/companies/{company_id}/schedule/trips", tags=["output"])
def get_trips(company_id:str, trip_type:str=Query(None)):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    trips=s.trips
    if trip_type: trips=[t for t in trips if t.trip_type==trip_type]
    return {"total":len(trips),"trips":[{"trip_id":t.trip_id,"trip_type":t.trip_type,"vehicle_id":t.vehicle_id,"departure_time":t.departure_time,"arrival_time":t.arrival_time,"passengers":t.passenger_count,"female":t.female_count,"dead_km":round(t.dead_distance_m/1000,2),"cost_inr":t.cost_inr,"escort_required":t.escort_required,"shift_time":t.shift_time} for t in trips]}

@app.get("/companies/{company_id}/schedule/duties", tags=["output"])
def get_duties(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"total":len(s.duties),"duties":s.duties}

@app.get("/companies/{company_id}/schedule/timeline", tags=["output"])
def get_timeline(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.vehicle_shifts: raise HTTPException(404,"No schedule yet")
    return {"timeline":build_timeline_view(s.vehicle_shifts)}

@app.get("/companies/{company_id}/schedule/unassigned", tags=["output"])
def get_unassigned(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"total":len(s.unassigned),"unassigned":[{"demand_id":d.demand_id,"trip_type":d.trip_type,"target_time":d.target_time,"departure_time":d.departure_time,"employees":d.count,"female":d.female_count} for d in s.unassigned]}

@app.get("/companies/{company_id}/schedule/summary", tags=["output"])
def get_summary(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return s.schedule_summary

@app.get("/companies/{company_id}/safety-triggers", tags=["output"])
def get_safety(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"total":len(s.safety_triggers),"triggers":s.safety_triggers}

@app.get("/companies/{company_id}/escort-duties", tags=["output"])
def get_escorts(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    return {"total":len(s.escort_duties),"escort_duties":s.escort_duties}

@app.get("/companies/{company_id}/demand-timeline", tags=["output"])
def get_demand_timeline(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.demands: raise HTTPException(404,"Run schedule first")
    summary=get_demand_summary(s.demands)
    by_hour={}
    for d in s.demands:
        h=d.departure_time[:2]+":00"; by_hour.setdefault(h,{"hour":h,"login":0,"logout":0,"total":0})
        by_hour[h][d.trip_type]+=d.count; by_hour[h]["total"]+=d.count
    return {"summary":summary,"by_hour":sorted(by_hour.values(),key=lambda x:x["hour"]),"demands":[{"demand_id":d.demand_id,"trip_type":d.trip_type,"target_time":d.target_time,"departure_time":d.departure_time,"employees":d.count,"female":d.female_count,"has_vip":d.has_vip} for d in s.demands]}

@app.get("/companies/{company_id}/vehicle-utilization", tags=["output"])
def get_utilization(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    if not s.vehicle_shifts: raise HTTPException(404,"No schedule yet")
    return calculate_metrics(s.vehicle_shifts)

@app.post("/companies/{company_id}/no-show", tags=["operations"])
def no_show(company_id:str, employee_id:str=Body(...), trip_id:str=Body(...)):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    for vs in s.vehicle_shifts:
        for trip in vs.trips:
            if trip.trip_id==trip_id:
                before=trip.passenger_count
                trip.employees=[e for e in trip.employees if str(e.get("id"))!=str(employee_id)]
                trip.stop_sequence=[st for st in trip.stop_sequence if str(st.get("employee_id"))!=str(employee_id)]
                return {"message":f"Employee {employee_id} removed","before":before,"after":trip.passenger_count}
    raise HTTPException(404,"Trip not found")

@app.delete("/companies/{company_id}/schedule", tags=["operations"])
def clear_schedule(company_id:str):
    s=tenant_manager.get(company_id)
    if not s: raise HTTPException(404)
    s.reset_schedule(); return {"message":"Schedule cleared"}

# ── Config ────────────────────────────────────────────────────────────────────
@app.get("/vehicle-types", tags=["config"])
def vehicle_types(): return {"vehicle_types":[{"type":k,"category":v["category"],"total_seats":v["total_seats"],"cost_capacity":v["cost_capacity"],"comfort_capacity":v["comfort_capacity"],"comfort_eligible":v.get("comfort_eligible",False)} for k,v in VEHICLE_SPECS.items() if k not in ("sedan","suv","bus")]}

@app.get("/distance-status", tags=["config"])
def distance_status():
    from services.distance import distance_system_status
    return distance_system_status()

@app.get("/osrm-status", tags=["config"])
def osrm_status():
    from services.osrm import server_status
    return server_status()

@app.get("/cache-stats", tags=["config"])
def cache_stats_ep():
    from services.distance_cache import stats
    return {"cache": stats()}

@app.delete("/cache-clear", tags=["config"])
def cache_clear():
    from services.distance_cache import clear_stale
    return {"deleted": clear_stale()}

@app.get("/vehicle-preferences", tags=["config"])
def vehicle_prefs(): return {"preferences":get_preference_options()}

# ── Tracking WebSocket ────────────────────────────────────────────────────────
@app.websocket("/ws/driver/{driver_id}")
async def driver_ws(websocket:WebSocket, driver_id:str, duty_id:str=None):
    await websocket.accept(); tracking_manager.driver_connected(driver_id, duty_id)
    try:
        while True:
            data=await websocket.receive_json()
            if data.get("type")=="location":
                result=tracking_manager.process_location_update(driver_id,data.get("lat",0),data.get("lng",0),data.get("speed",0),data.get("heading",0),data.get("duty_id",duty_id))
                await tracking_manager.broadcast_to_dashboard(result["broadcast"])
                await websocket.send_json({"type":"ack","status":"ok"})
    except WebSocketDisconnect: tracking_manager.driver_disconnected(driver_id)

@app.websocket("/ws/dashboard")
async def dashboard_ws(websocket:WebSocket):
    await websocket.accept(); tracking_manager.add_dashboard_client(websocket)
    try:
        while True: await websocket.receive_text()
    except WebSocketDisconnect: tracking_manager.remove_dashboard_client(websocket)

@app.get("/tracking/fleet", tags=["tracking"])
def fleet_overview():
    drivers=[]
    for c in tenant_manager.list_companies():
        cs=tenant_manager.get(c["company_id"])
        if cs and cs.fleet_df is not None: drivers.extend(cs.fleet_df.to_dict("records"))
    return tracking_manager.get_fleet_overview(drivers)

# ── Legacy endpoints ──────────────────────────────────────────────────────────
@app.post("/upload-data", tags=["legacy"])
async def legacy_upload(employees:UploadFile=File(...), fleet:UploadFile=File(...)):
    try:
        emp_df=_csv(employees); fleet_df=_csv(fleet); validate_employees(emp_df)
        enriched=enrich_fleet(fleet_df)
        state.employees_df=emp_df; state.fleet_df=enriched; state.drivers_df=enriched
        state.reset_routes()
        return {"message":"Uploaded","employees":len(emp_df),"fleet_units":len(fleet_df),"vehicle_types_found":enriched["vehicle_type"].unique().tolist()}
    except Exception as e: raise HTTPException(500, str(e))

@app.post("/upload-escorts", tags=["legacy"])
async def legacy_escorts(escorts:UploadFile=File(...)):
    state.escorts_df=_csv(escorts); return {"message":"Escorts uploaded","escorts":len(state.escorts_df)}

@app.post("/generate-routes", tags=["legacy"])
def legacy_generate(preference:str=Query("all"), priority:str=Query("cost")):
    if not state.data_loaded: raise HTTPException(400,"Upload data first")
    try:
        cfg=make_company("DEFAULT","Default Company",12.9716,77.5946)
        cfg.vehicle.capacity_mode=priority; cfg.scheduler.vehicle_preference=preference
        cs=tenant_manager.get("DEFAULT") or tenant_manager.register(cfg)
        cs.employees_df=state.employees_df; cs.fleet_df=state.fleet_df; cs.escorts_df=state.escorts_df
        office=cfg.primary_office()
        fleet=filter_fleet_by_preference(enrich_fleet(state.fleet_df,priority),preference)
        demands=build_demand_timeline(state.employees_df,cfg)
        scheduler=TripChainScheduler(cfg,fleet,office.latitude,office.longitude)
        vehicle_shifts,unassigned=scheduler.schedule(demands)
        duties=build_duties_from_shifts(vehicle_shifts,cfg)
        summary=get_schedule_summary(vehicle_shifts,unassigned)
        state.vehicle_shifts=vehicle_shifts; state.trips=[t for vs in vehicle_shifts for t in vs.trips]
        state.duties=duties; state.unassigned=unassigned; state.schedule_summary=summary
        cs.vehicle_shifts=vehicle_shifts; cs.trips=state.trips; cs.duties=duties; cs.unassigned=unassigned; cs.schedule_summary=summary
        return GenerateRoutesResponse(routes_generated=summary["total_trips"],duties_created=len(duties),escort_duties_created=0,safety_triggers=0,constraint_violations=0,message=f"{summary['total_trips']} trips | {summary['vehicles_active']} vehicles | {summary['avg_utilization_pct']}% util")
    except Exception as e: logger.exception("Legacy error"); raise HTTPException(500,str(e))

@app.get("/routes", tags=["legacy"])
def legacy_routes():
    if not state.trips: raise HTTPException(404,"No schedule. Use /companies/{id}/schedule")
    return {"total":len(state.trips),"routes":[{"route_id":t.trip_id,"shift_time":t.shift_time,"trip_type":t.trip_type,"driver_id":t.vehicle_id,"stops":t.stop_sequence,"total_distance_m":t.total_distance_m,"dead_distance_m":t.dead_distance_m} for t in state.trips]}

@app.get("/duties", tags=["legacy"])
def legacy_duties():
    if not state.duties: raise HTTPException(404)
    return {"total":len(state.duties),"duties":state.duties}

@app.get("/joined-duties", tags=["legacy"])
def legacy_joined():
    if not state.vehicle_shifts: raise HTTPException(404)
    from services.safety import is_night_shift
    result=[]
    for vs in state.vehicle_shifts:
        for i,t in enumerate(vs.trips):
            result.append({"route_id":t.trip_id,"shift_time":t.shift_time,"shift_type":"night" if is_night_shift(t.shift_time) else "morning","driver":{"driver_id":vs.vehicle_id,"vehicle_id":vs.vehicle_number,"vehicle_class":vs.vehicle_type,"dead_distance_km":round(t.dead_distance_m/1000,2)},"duty":{"estimated_start":t.departure_time,"estimated_end":t.arrival_time,"duration_minutes":t.estimated_duration_min},"passengers":{"total":t.passenger_count,"female_count":t.female_count,"male_count":t.passenger_count-t.female_count,"list":t.stop_sequence},"safety":{"status":"ESCORT_REQUIRED" if t.escort_required else "CLEAR","escort_required":t.escort_required,"escort_assigned":False,"triggers":[]},"escort":None,"cost":{"total_cost_inr":t.cost_inr}})
    return {"total":len(result),"duties":result}

@app.get("/safety-triggers", tags=["legacy"])
def legacy_safety(): return {"total":0,"triggers":[]}

@app.get("/escort-duties", tags=["legacy"])
def legacy_esc(): return {"total":0,"escort_duties":[]}

@app.get("/cost-summary", tags=["legacy"])
def legacy_cost():
    if not state.schedule_summary: raise HTTPException(404)
    s=state.schedule_summary
    return {"summary":{"total_routes":s.get("total_trips",0),"grand_total_inr":s.get("total_cost_inr",0)},"by_shift":[]}

@app.get("/ml/driver-scores", tags=["legacy"])
def legacy_scores(): return {"total":len(state.driver_scores),"scores":list(state.driver_scores.values())}

@app.get("/audit-log", tags=["legacy"])
def legacy_audit(): return {"total":0,"records":[]}

@app.get("/driver-summary", tags=["legacy"])
def legacy_driver_summary():
    if not state.vehicle_shifts: raise HTTPException(404)
    return {"drivers":[{"driver_id":vs.vehicle_id,"driver_name":vs.driver_name,"vehicle_type":vs.vehicle_type,"duties":vs.total_trips,"total_minutes":vs.active_min} for vs in state.vehicle_shifts if vs.trips]}

@app.delete("/reset", tags=["legacy"])
def legacy_reset(): state.__init__(); return {"message":"State cleared"}
