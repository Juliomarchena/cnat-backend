import json,os,time,glob,copernicusmarine as cm
os.makedirs("datos",exist_ok=True); R={}
d=cm.describe(product_id="WAVE_GLO_PHY_SWH_L3_NRT_014_001",disable_progress_bar=True)
R["datasets"]=[(x.dataset_id,[ [s.service_name for s in p.services] for v in x.versions for p in v.parts]) for p in d.products for x in p.datasets]
print(R["datasets"])
import resource
for ds,_ in R["datasets"]:
    try:
        t=time.time(); r=cm.get(dataset_id=ds,filter="*2026/12/*",output_directory="s",dry_run=True,disable_progress_bar=True)
        f=[str(getattr(x,"file_path",x)) for x in r.files]; R[ds]={"n":len(f),"ej":f[:2]+f[-1:],"mb":round(sum(getattr(x,"file_size",0) or 0 for x in r.files),1),"s":round(time.time()-t)}
    except Exception as e: R[ds]=repr(e)[:300]
    print(ds,R[ds],flush=True)
json.dump(R,open("datos/sat.json","w"),default=str)
try:
    import xarray as xr
    ds=[k for k in R if isinstance(R[k],dict) and R[k].get("n")][0]
    cm.get(dataset_id=ds,filter="*"+R[ds]["ej"][-1].split("/")[-1],output_directory="s",no_directories=True,disable_progress_bar=True)
    x=xr.open_dataset(glob.glob("s/**/*.nc",recursive=True)[0]); R["estructura"]=str(x)[:3000]; print(x)
except Exception as e: R["estructura"]=repr(e); print(repr(e))
json.dump(R,open("datos/sat.json","w"),default=str)
