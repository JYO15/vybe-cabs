
import logging,math
from datetime import datetime,timedelta
from typing import Dict,List
import numpy as np
logger=logging.getLogger(__name__)
MIN_SCORE_WOMEN_ROUTE=0.80
WEIGHTS={"on_time_rate":0.30,"completion_rate":0.25,"cancellation_rate":0.20,"avg_rating":0.15,"complaint_rate":0.10}
class DriverScoringEngine:
    def __init__(self): self._scores={}
    def compute_scores(self,records):
        if not records: return {}
        import pandas as pd; df=pd.DataFrame(records); df["date"]=pd.to_datetime(df["date"])
        scores={}
        for did,group in df.groupby("driver_id"):
            scores[str(did)]=self._score(str(did),group)
            self._scores[str(did)]=scores[str(did)]
        return scores
    def get_score(self,did): return self._scores.get(str(did),self._default(did))
    def generate_sample_history(self,driver_ids,days=90):
        records=[]; now=datetime.utcnow()
        for did in driver_ids:
            seed=hash(did)%100; np.random.seed(seed)
            bon=np.random.uniform(0.75,0.98); bc=np.random.uniform(0.85,1.0); bca=np.random.uniform(0.0,0.08); br=np.random.uniform(3.5,5.0)
            for day in range(days):
                date=now-timedelta(days=day)
                n=np.random.choice([0,1,2,3],p=[0.2,0.4,0.3,0.1])
                for _ in range(n):
                    records.append({"driver_id":did,"date":date,"on_time":np.random.random()<bon,"delay_minutes":0 if np.random.random()<bon else int(np.random.exponential(8)),"completed":np.random.random()<bc,"cancelled":np.random.random()<bca,"rating":round(float(np.clip(np.random.normal(br,0.5),1.0,5.0)),1),"had_women":np.random.random()<0.4,"safety_incident":np.random.random()<0.005})
        logger.info("Generated %d sample performance records for %d drivers.",len(records),len(driver_ids))
        return records
    def _score(self,did,df):
        now=datetime.utcnow(); df=df.copy()
        df["days_ago"]=(now-df["date"]).dt.days
        df["weight"]=df["days_ago"].apply(lambda d:math.exp(-d*math.log(2)/30))
        tw=df["weight"].sum()
        if tw==0: return self._default(did)
        def wavg(col): return (df[col]*df["weight"]).sum()/tw
        ot=wavg("on_time"); cp=wavg("completed"); ca=wavg("cancelled"); rt=wavg("rating")/5.0; cm=wavg("safety_incident")
        rel=max(0.0,min(1.0,ot*0.30+cp*0.25+(1-ca)*0.20+rt*0.15+(1-min(cm*10,1.0))*0.10))
        pref=rel>=MIN_SCORE_WOMEN_ROUTE and df["safety_incident"].sum()==0
        return {"driver_id":did,"reliability_score":round(rel,4),"on_time_rate":round(float(ot),4),"completion_rate":round(float(cp),4),"cancellation_rate":round(float(ca),4),"avg_rating":round(float(rt*5.0),2),"total_duties":len(df),"preferred_for_women":bool(pref),"last_updated":datetime.utcnow().isoformat()}
    def update_score_after_duty(self,did,on_time,completed,cancelled=False,rating=5.0,safety_incident=False):
        cur=self.get_score(did); a=0.2
        def ema(o,n): return a*n+(1-a)*o
        rel=max(0.0,min(1.0,ema(cur["on_time_rate"],1.0 if on_time else 0.0)*0.30+ema(cur["completion_rate"],1.0 if completed else 0.0)*0.25+(1-ema(cur["cancellation_rate"],1.0 if cancelled else 0.0))*0.20+ema(cur["avg_rating"]/5.0,rating/5.0)*0.15+(1-0.0)*0.10))
        updated={**cur,"reliability_score":round(rel,4),"last_updated":datetime.utcnow().isoformat()}
        self._scores[did]=updated; return updated
    def _default(self,did): return {"driver_id":str(did),"reliability_score":0.75,"on_time_rate":0.80,"completion_rate":0.90,"cancellation_rate":0.05,"avg_rating":4.0,"total_duties":0,"preferred_for_women":False,"last_updated":None}
driver_scorer=DriverScoringEngine()
