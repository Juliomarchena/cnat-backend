"""Olas pronosticadas por GFS-Wave (NOAA) tal como salieron cada día, en las celdas de los puertos. Solo prueba."""
import json,os,re,sys,datetime as dt,concurrent.futures as cf,urllib.request,threading,time
import numpy as np,eccodes as ec
B="https://noaa-gfs-bdp-pds.s3.amazonaws.com"
P={"tala2":(-4.5,-81.5),"paita":(-5.0,-81.5),"lobos":(-7.0,-80.5),"salav":(-8.5,-79.25),"chimb":(-9.0,-79.0),"chan":(-11.5,-77.75),"call":(-12.0,-77.5),"pisco":(-14.0,-76.5),"sjuan":(-15.5,-75.25),"mata":(-17.0,-72.5),"ilom2":(-17.5,-71.5)}
def get(u,r=None):
    for i in range(4):
        try:
            q=urllib.request.Request(u,headers={"Range":r} if r else {}); return urllib.request.urlopen(q,timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code==404: return None
        except Exception: pass
        time.sleep(1+2*i)
    return None
IX={}
def punto(lat,lon,v,ni,nj):       # 0.25°, de 90 a -90 y de 0 a 359.75: la celda de mar más cercana (hasta 0.5°)
    j0,i0=round((90-lat)*4),round((lon%360)*4); best=None
    for d in range(3):
        for j in range(j0-d,j0+d+1):
            for i in range(i0-d,i0+d+1):
                x=v[j*ni+i]
                if x<9000 and x==x:
                    k=(j-j0)**2+(i-i0)**2
                    if best is None or k<best[0]: best=(k,float(x))
        if best: return round(best[1],2)
    return None
def uno(t):
    dia,f=t; u=f"{B}/gfs.{dia:%Y%m%d}/00/wave/gridded/gfswave.t00z.global.0p25.f{f:03d}.grib2"
    ix=get(u+".idx")
    if not ix: return None
    L=ix.decode().strip().split("\n"); s=[int(x.split(":")[1]) for x in L]+[None]; out={}
    for k,x in enumerate(L):
        n=x.split(":")[3]
        if n not in("HTSGW","PERPW","DIRPW"): continue
        b=get(u,f"bytes={s[k]}-{'' if s[k+1] is None else s[k+1]-1}")
        if not b: return None
        h=ec.codes_new_from_message(b); ec.codes_set(h,"missingValue",9999)
        v=ec.codes_get_values(h); ni,nj=ec.codes_get(h,"Ni"),ec.codes_get(h,"Nj"); ec.codes_release(h)
        for p,(a,o) in P.items(): out.setdefault(p,{})[n]=punto(a,o,v,ni,nj)
    return [f"{dia:%Y-%m-%d}",f,{p:[d.get("HTSGW"),d.get("PERPW"),d.get("DIRPW")] for p,d in out.items()}]
def main():
    T=[]; d=dt.date(2023,12,20)
    while d<=dt.date(2026,12,22):
        T+=[(d,f) for f in(0,6,12,18)]
        if d>=dt.date(2025,1,1): T+=[(d,24*l+h) for l in(1,3,5) for h in(6,12,18,24)]
        d+=dt.timedelta(1)
    print(len(T),"pedidos",flush=True); r=[];ini=time.time()
    with cf.ThreadPoolExecutor(12) as x:
        for k,o in enumerate(x.map(uno,T)):
            if o: r.append(o)
            if k%500==0: print(k,len(r),round(time.time()-ini),"s",flush=True)
    os.makedirs("datos",exist_ok=True); json.dump(r,open("datos/gfs.json","w"),separators=(",",":")); print("listos",len(r),"de",len(T))
main()
