
import logging
from datetime import datetime,timedelta
from typing import Any,Dict,List,Optional,Tuple
logger=logging.getLogger(__name__)
def _parse_hour(s):
    try: return int(str(s).split(":")[0])
    except: return None
def is_night_shift(s):
    h=_parse_hour(s); return h is not None and (h>=18 or h<6)
def is_early_morning(s):
    h=_parse_hour(s); return h is not None and 0<=h<6
def is_late_night(s):
    h=_parse_hour(s); return h is not None and (h>=22 or h<6)
def _is_woman(stop): return stop.get("gender","").lower() in ("female","f","woman","women")
def adjust_capacity_for_escort(base,shift,has_women):
    if not has_women or not is_night_shift(shift): return base
    return max(1,base-1)
def apply_safety_rules(routes,employees_df):
    gender_map={}
    if employees_df is not None and "gender" in employees_df.columns:
        gender_map={str(r["id"]):str(r["gender"]).strip().lower() for _,r in employees_df.iterrows()}
    safe=[]; triggers=[]
    for route in routes:
        shift=route["shift_time"]
        if not is_night_shift(shift): safe.append({**route,"safety_checked":True}); continue
        stops=[{**s,"gender":gender_map.get(str(s.get("employee_id","")),"unknown")} for s in route["stops"]]
        women=[s for s in stops if _is_woman(s)]; men=[s for s in stops if not _is_woman(s)]
        if women and (not men or len(women)==1):
            triggers.append({"route_id":route["route_id"],"shift_time":shift,"reason":f"Night route — {len(women)} women passengers require escort","escort_mandatory":True,"women_count":len(women),"total_passengers":len(stops),"last_drop_female":bool(stops) and _is_woman(stops[-1]),"stop_sequence":stops,"women_ids":[s.get("employee_id") for s in women]})
        safe.append({**route,"stops":stops,"safety_checked":True})
    return safe,triggers
