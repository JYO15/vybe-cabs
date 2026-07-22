
import logging,uuid
from datetime import datetime,timedelta
logger=logging.getLogger(__name__)
ESCORT_COST=500; RETURN_RATE=15; SPD=30
def assign_escorts(triggers,routes,escorts_df,base):
    if base is None: base={"latitude":12.9716,"longitude":77.5946}
    pool=escorts_df.to_dict(orient="records") if escorts_df is not None and not escorts_df.empty else []
    duties=[]
    for t in triggers:
        route=next((r for r in routes if r.get("route_id")==t["route_id"]),{})
        shift=t["shift_time"]; escort=_pick(pool,shift)
        if escort: pool=[e for e in pool if e["id"]!=escort["id"]]
        n=len(route.get("stops",[])); dist=(route.get("total_distance_m",0) or 0)
        dur=int((dist/1000/SPD)*60)+n*3
        try: end=(datetime.strptime(shift,"%H:%M")+timedelta(minutes=dur)).strftime("%H:%M")
        except: end="N/A"
        status="assigned" if escort else "UNASSIGNED — manual action required"
        duties.append({"escort_duty_id":str(uuid.uuid4()),"type":"escort_with_passengers","escort_id":str(escort["id"]) if escort else None,"escort_name":escort.get("name","") if escort else None,"route_id":t["route_id"],"shift_time":shift,"trigger_reason":t["reason"],"escort_mandatory":True,"estimated_start":shift,"estimated_end":end,"duration_minutes":dur,"n_stops":n,"distance_m":dist,"cost_inr":ESCORT_COST,"status":status})
    return duties
def _pick(pool,shift):
    dt=_pt(shift)
    for e in pool:
        af=_pt(str(e.get("available_from","00:00"))); at=_pt(str(e.get("available_to","23:59")))
        if dt and af and at and af<=dt<=at: return e
        elif dt is None: return e
    return None
def _pt(t):
    for fmt in ("%H:%M","%H:%M:%S"):
        try: return datetime.strptime(str(t).strip(),fmt)
        except: pass
    return None
