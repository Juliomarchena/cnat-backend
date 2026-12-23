"""Olas medidas por satélite (Copernicus, L3) frente al Perú, un satélite por trabajo. Solo prueba."""
import json,os,sys,glob,shutil,time,copernicusmarine as cm,xarray as xr,numpy as np
s=sys.argv[1]; D=f"cmems_obs-wave_glo_phy-swh_nrt_{s}-l3_PT1S"; out=[]; ini=time.time(); os.makedirs("datos",exist_ok=True); primero=True
for y in(2024,2025,2026):
    for m in range(1,13):
        try: cm.get(dataset_id=D,filter=f"*/{y}/{m:02d}/*",output_directory="s",no_directories=True,disable_progress_bar=True)
        except Exception as e: print(y,m,repr(e)[:120],flush=True); continue
        k=0
        for f in glob.glob("s/*.nc"):
            try:
                with xr.open_dataset(f) as x:
                    if primero: print(x,flush=True); primero=False
                    la=x["latitude"].values; lo=(x["longitude"].values+180)%360-180; i=(la>-19.5)&(la<-3)&(lo>-87)&(lo<-70)
                    if i.any():
                        v=x["VAVH"].values[i]; t=x["time"].values[i].astype("datetime64[s]").astype("int64")
                        for a in zip(t.tolist(),la[i].round(3).tolist(),lo[i].round(3).tolist(),v.astype(float).round(2).tolist()):
                            if a[3]==a[3]: out.append(a); k+=1
            except Exception as e: print(f,repr(e)[:100])
        shutil.rmtree("s",ignore_errors=True); print(s,y,m,k,round(time.time()-ini),"s",flush=True)
json.dump(out,open(f"datos/{s}.json","w"),separators=(",",":")); print("total",len(out))
