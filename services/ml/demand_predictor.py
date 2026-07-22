
import logging,math
from datetime import datetime,timedelta
from typing import Dict,List,Optional
import numpy as np
logger=logging.getLogger(__name__)
class DemandPredictor:
    def __init__(self): self._profiles={}; self._ready=False
    def fit(self,records):
        if not records: return {"status":"no_data"}
        import pandas as pd; df=pd.DataFrame(records); df["date"]=pd.to_datetime(df["date"]); df["day_of_week"]=df["date"].dt.dayofweek
        for shift,group in df.groupby("shift_time"):
            avg=float(group["employee_count"].mean())
            day_avgs=group.groupby("day_of_week")["employee_count"].mean()
            day_factors={d:round(float(day_avgs.get(d,avg))/avg,3) for d in range(7)}
            escort_rate=float(group["escorts_used"].sum()/max(group["routes_required"].sum(),1)) if "escorts_used" in group else 0.3
            self._profiles[str(shift)]={"avg":avg,"escort_rate":escort_rate,"day_factors":day_factors,"n":len(group)}
        self._ready=True
        logger.info("Demand model fitted on %d records across %d shifts.",len(df),len(self._profiles))
        return {"status":"fitted","shifts":list(self._profiles.keys())}
    def predict(self,shift_time,target_date=None):
        td=target_date or datetime.utcnow(); dow=td.weekday()
        if not self._ready or shift_time not in self._profiles: return self._default(shift_time)
        p=self._profiles[shift_time]; base=p["avg"]; factor=p["day_factors"].get(dow,1.0)
        emp=round(base*factor); vehs=math.ceil(emp/5); escorts=round(vehs*p["escort_rate"])
        conf=min(1.0,p["n"]/30)
        return {"shift_time":shift_time,"target_date":td.strftime("%Y-%m-%d"),"day_of_week":["Mon","Tue","Wed","Thu","Fri","Sat","Sun"][dow],"predicted_employees":emp,"predicted_vehicles":vehs,"predicted_escorts":escorts,"escort_probability":round(p["escort_rate"],2),"predicted_cost_inr":vehs*800,"day_factor":round(factor,2),"confidence":round(conf,2),"warnings":[]}
    def predict_week(self,shifts):
        today=datetime.utcnow(); return [self.predict(s,today+timedelta(days=d)) for d in range(7) for s in shifts]
    def generate_sample_history(self,shifts,days=60,base=None):
        records=[]; now=datetime.utcnow(); base=base or {s:15 for s in shifts}
        for day in range(days):
            date=now-timedelta(days=day); dow=date.weekday()
            for s in shifts:
                b=base.get(s,15); df={0:1.1,1:1.0,2:1.0,3:1.0,4:0.85,5:0.5,6:0.3}.get(dow,1.0)
                emp=max(1,round(b*df*np.random.normal(1.0,0.1))); vehs=math.ceil(emp/5)
                records.append({"date":date,"shift_time":s,"day_of_week":dow,"employee_count":emp,"routes_required":vehs,"vehicles_used":vehs,"escorts_used":round(vehs*0.3),"avg_cost_inr":vehs*np.random.uniform(700,1000)})
        return records
    def _default(self,s): return {"shift_time":s,"predicted_employees":15,"predicted_vehicles":3,"predicted_escorts":1,"escort_probability":0.30,"predicted_cost_inr":2400,"day_factor":1.0,"confidence":0.10,"warnings":["No history — using defaults"]}
demand_predictor=DemandPredictor()
