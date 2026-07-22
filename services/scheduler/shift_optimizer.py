
import logging
from typing import List,Tuple
from services.scheduler.demand_builder import TripDemand,_t2m
logger=logging.getLogger(__name__)
def optimize(vehicle_shifts,unassigned,config,fleet_df,office_lat,office_lng):
    if not unassigned: return vehicle_shifts,unassigned
    logger.info("Optimizer: %d unassigned demands",len(unassigned))
    from services.scheduler.trip_chainer import TripChainScheduler
    scheduler=TripChainScheduler(config,fleet_df,office_lat,office_lng)
    orig=config.vehicle.max_idle_between_trips_min
    config.vehicle.max_idle_between_trips_min=120
    still=[]
    for demand in sorted(unassigned,key=lambda d:d.priority,reverse=True):
        if not scheduler._assign(demand,vehicle_shifts): still.append(demand)
    config.vehicle.max_idle_between_trips_min=orig
    logger.info("Optimizer resolved %d/%d unassigned",len(unassigned)-len(still),len(unassigned))
    return vehicle_shifts,still
def calculate_metrics(vehicle_shifts):
    active=[vs for vs in vehicle_shifts if vs.trips]
    if not active: return {"vehicles_total":len(vehicle_shifts),"vehicles_active":0,"vehicles_unused":len(vehicle_shifts),"trips_total":0,"avg_trips_per_veh":0,"max_trips_single":0,"avg_utilization":0,"total_dead_km":0,"avg_dead_km":0,"total_road_km":0,"total_cost_inr":0,"escort_trips":0,"per_vehicle":[]}
    return {"vehicles_total":len(vehicle_shifts),"vehicles_active":len(active),"vehicles_unused":len(vehicle_shifts)-len(active),"trips_total":sum(vs.total_trips for vs in active),"avg_trips_per_veh":round(sum(vs.total_trips for vs in active)/len(active),1),"max_trips_single":max(vs.total_trips for vs in active),"avg_utilization":round(sum(vs.utilization_pct for vs in active)/len(active),1),"total_dead_km":round(sum(vs.total_dead_km for vs in active),2),"avg_dead_km":round(sum(vs.total_dead_km for vs in active)/len(active),2),"total_road_km":round(sum(vs.total_road_km for vs in active),2),"total_cost_inr":round(sum(sum(t.cost_inr for t in vs.trips) for vs in active),2),"escort_trips":sum(1 for vs in active for t in vs.trips if t.escort_required),"efficiency_rating":"Excellent" if round(sum(vs.utilization_pct for vs in active)/len(active),1)>=75 else "Good" if round(sum(vs.utilization_pct for vs in active)/len(active),1)>=60 else "Fair" if round(sum(vs.utilization_pct for vs in active)/len(active),1)>=45 else "Poor","per_vehicle":[{"vehicle_id":vs.vehicle_id,"driver_name":vs.driver_name,"vehicle_type":vs.vehicle_type,"vehicle_number":vs.vehicle_number,"trips":vs.total_trips,"utilization_pct":vs.utilization_pct,"dead_km":round(vs.total_dead_km,2),"road_km":round(vs.total_road_km,2),"idle_min":vs.idle_min,"cost_inr":round(sum(t.cost_inr for t in vs.trips),2)} for vs in vehicle_shifts]}
