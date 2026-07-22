
import uuid
from typing import Any,Dict,List
from services.scheduler.trip_chainer import VehicleShift,Trip
def build_duties_from_shifts(vehicle_shifts,config):
    duties=[]
    for vs in vehicle_shifts:
        for i,trip in enumerate(vs.trips):
            duties.append({"duty_id":str(uuid.uuid4()),"trip_id":trip.trip_id,"trip_number":i+1,"trip_type":trip.trip_type,"vehicle_id":vs.vehicle_id,"driver_id":vs.driver_id,"driver_name":vs.driver_name,"vehicle_type":vs.vehicle_type,"vehicle_number":vs.vehicle_number,"passenger_capacity":vs.passenger_capacity,"shift_time":trip.shift_time,"departure_time":trip.departure_time,"arrival_time":trip.arrival_time,"duration_minutes":trip.estimated_duration_min,"n_stops":trip.passenger_count,"employees":[{"employee_id":e.get("id"),"name":e.get("name",""),"gender":e.get("gender",""),"is_vip":e.get("is_vip",0)} for e in trip.employees],"stop_sequence":trip.stop_sequence,"total_distance_m":trip.total_distance_m,"dead_distance_m":trip.dead_distance_m,"is_first_trip":trip.is_first_trip,"cost_inr":trip.cost_inr,"escort_required":trip.escort_required,"escort_id":trip.escort_id,"vehicle_shift_start":vs.shift_start,"vehicle_shift_end":vs.shift_end})
    return duties
def build_timeline_view(vehicle_shifts):
    all_trips=[]
    for vs in vehicle_shifts:
        for i,trip in enumerate(vs.trips):
            all_trips.append({"time":trip.departure_time,"trip_id":trip.trip_id,"trip_type":trip.trip_type,"vehicle_id":vs.vehicle_id,"driver_name":vs.driver_name,"vehicle_type":vs.vehicle_type,"passengers":trip.passenger_count,"female":trip.female_count,"dead_km":round(trip.dead_distance_m/1000,2),"duration_min":trip.estimated_duration_min,"arrival":trip.arrival_time,"cost_inr":trip.cost_inr,"escort":trip.escort_required})
    all_trips.sort(key=lambda t:t["time"]); return all_trips
