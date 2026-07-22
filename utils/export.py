
import os,csv
OUTPUT_DIR=os.path.join(os.path.dirname(__file__),"..","data","output")
def ensure(): os.makedirs(OUTPUT_DIR,exist_ok=True); return OUTPUT_DIR
def _w(fp,rows):
    if not rows: return
    with open(fp,"w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0].keys()),extrasaction="ignore"); w.writeheader(); w.writerows(rows)
def export_routes_csv(routes): _w(os.path.join(ensure(),"routes.csv"),[{"route_id":r.get("route_id"),"shift_time":r.get("shift_time")} for r in routes])
def export_duties_csv(duties): _w(os.path.join(ensure(),"duties.csv"),duties)
def export_escort_duties_csv(e): _w(os.path.join(ensure(),"escorts.csv"),e)
def export_cost_summary_csv(c): _w(os.path.join(ensure(),"cost.csv"),c.get("by_shift",[]))
