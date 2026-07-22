
import os,json,logging
from typing import Dict,List,Optional
from config.company_config import CompanyConfig,make_company
logger=logging.getLogger(__name__)
TENANT_DIR=os.path.join(os.path.dirname(__file__),"..","..","data","companies")

class CompanyState:
    def __init__(self,config):
        self.config=config; self.employees_df=self.fleet_df=self.escorts_df=None
        self.vehicle_shifts=[]; self.trips=[]; self.duties=[]; self.demands=[]
        self.unassigned=[]; self.safety_triggers=[]; self.escort_duties=[]
        self.schedule_summary={}; self.driver_scores={}; self.last_scheduled=None
    def reset_schedule(self):
        self.vehicle_shifts=[]; self.trips=[]; self.duties=[]; self.demands=[]
        self.unassigned=[]; self.safety_triggers=[]; self.escort_duties=[]; self.schedule_summary={}
    @property
    def data_loaded(self): return self.employees_df is not None and self.fleet_df is not None

class TenantManager:
    def __init__(self): self._companies={}; self._load()
    def register(self,config):
        s=CompanyState(config); self._companies[config.company_id]=s
        os.makedirs(TENANT_DIR,exist_ok=True)
        config.save(os.path.join(TENANT_DIR,f"{config.company_id}.json"))
        logger.info("Company registered: %s",config.company_id); return s
    def get(self,cid): return self._companies.get(cid)
    def get_or_raise(self,cid):
        s=self.get(cid)
        if not s: raise ValueError(f"Company {cid} not found")
        return s
    def list_companies(self): return [{"company_id":s.config.company_id,"company_name":s.config.company_name,"industry":s.config.industry,"data_loaded":s.data_loaded,"active":s.config.active,"offices":[{"name":o.name,"lat":o.latitude,"lng":o.longitude} for o in s.config.offices]} for s in self._companies.values()]
    def update_config(self,cid,updates):
        s=self.get_or_raise(cid); d=s.config.to_dict(); d.update(updates)
        s.config=CompanyConfig.from_dict(d)
        s.config.save(os.path.join(TENANT_DIR,f"{cid}.json")); return s
    def delete(self,cid):
        if cid in self._companies: del self._companies[cid]
        p=os.path.join(TENANT_DIR,f"{cid}.json")
        if os.path.exists(p): os.remove(p)
    def _load(self):
        os.makedirs(TENANT_DIR,exist_ok=True)
        for fname in os.listdir(TENANT_DIR):
            if fname.endswith(".json"):
                try:
                    cfg=CompanyConfig.load(os.path.join(TENANT_DIR,fname))
                    self._companies[cfg.company_id]=CompanyState(cfg)
                    logger.info("Loaded company: %s",cfg.company_id)
                except Exception as e: logger.warning("Failed to load %s: %s",fname,e)

tenant_manager=TenantManager()
