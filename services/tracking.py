
import logging,math
from datetime import datetime
from typing import Any,Dict,List,Optional,Set
from collections import defaultdict
logger=logging.getLogger(__name__)
def _now(): return datetime.utcnow().isoformat()
def _hav(lat1,lon1,lat2,lon2):
    R=6_371_000; p1,p2=math.radians(lat1),math.radians(lat2)
    dp,dl=math.radians(lat2-lat1),math.radians(lon2-lon1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return R*2*math.atan2(math.sqrt(a),math.sqrt(1-a))
class TrackingManager:
    def __init__(self): self._locations={}; self._connected=set(); self._dashboards=set(); self._states={}; self._duties={}
    def driver_connected(self,did,duty_id=None):
        self._connected.add(did); self._states[did]="idle"
        if duty_id: self._duties[did]=duty_id
        return {"status":"connected","driver_id":did,"timestamp":_now()}
    def driver_disconnected(self,did): self._connected.discard(did)
    def get_online_drivers(self): return list(self._connected)
    def process_location_update(self,driver_id,lat,lng,speed=0,heading=0,duty_id=None):
        state="moving" if speed>3 else "idle"
        self._states[driver_id]=state
        loc={"driver_id":driver_id,"latitude":lat,"longitude":lng,"speed_kmh":round(speed,1),"vehicle_state":state,"duty_id":duty_id or self._duties.get(driver_id),"timestamp":_now()}
        self._locations[driver_id]=loc
        return {"location":loc,"alerts":[],"broadcast":{"type":"location_update","driver_id":driver_id,"lat":lat,"lng":lng,"speed_kmh":speed,"vehicle_state":state,"timestamp":_now()}}
    def get_all_locations(self): return list(self._locations.values())
    def get_driver_location(self,did): return self._locations.get(did)
    def add_dashboard_client(self,ws): self._dashboards.add(ws)
    def remove_dashboard_client(self,ws): self._dashboards.discard(ws)
    async def broadcast_to_dashboard(self,msg):
        dead=set()
        for ws in self._dashboards:
            try: await ws.send_json(msg)
            except: dead.add(ws)
        self._dashboards-=dead
    def get_fleet_overview(self,drivers):
        result=[{"driver_id":str(d.get("id","")),"driver_name":d.get("driver_name",""),"vehicle_type":d.get("vehicle_type",""),"vehicle_id":d.get("vehicle_number",""),"online":str(d.get("id","")) in self._connected,"state":self._states.get(str(d.get("id","")),"unknown"),"duty_id":self._duties.get(str(d.get("id",""))),"last_lat":self._locations.get(str(d.get("id",{})),{}).get("latitude"),"last_lng":self._locations.get(str(d.get("id",{})),{}).get("longitude"),"last_seen":self._locations.get(str(d.get("id",{})),{}).get("timestamp")} for d in drivers]
        online=sum(1 for d in result if d["online"])
        return {"total_drivers":len(result),"online":online,"offline":len(result)-online,"on_duty":sum(1 for d in result if d["state"]=="moving"),"idle":sum(1 for d in result if d["state"]=="idle"),"drivers":result}
tracking_manager=TrackingManager()
