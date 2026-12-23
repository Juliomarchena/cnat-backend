import asyncio,json,os,resource,time,logging; logging.basicConfig(level=20)
from olas_estimacion import calcular
t=time.time(); v=asyncio.run(calcular()); os.makedirs("datos",exist_ok=True); json.dump(v,open("datos/gfs.json","w"))
print(json.dumps(v)); print("segundos",round(time.time()-t),"memoria MB",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss//1024)
