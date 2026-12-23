"""Trenes de olas (swell 1-3 y mar de viento) de GFS-Wave, tal como se pronosticaron. Solo prueba."""
import json,os,time,datetime as dt,concurrent.futures as cf,urllib.request,urllib.error
import eccodes as ec
B="https://noaa-gfs-bdp-pds.s3.amazonaws.com"
P={"tala2":(-4.5,-81.5),"paita":(-5.0,-81.5),"lobos":(-7.0,-80.5),"salav":(-8.5,-79.25),"chimb":(-9.0,-79.0),"chan":(-11.5,-77.75),"call":(-12.0,-77.5),"pisco":(-14.0,-76.5),"sjuan":(-15.5,-75.25),"mata":(-17.0,-72.5),"ilom2":(-17.5,-71.5)}
Q=("SWELL","SWPER","SWDIR","WVHGT","WVPER","WVDIR")
def get(u,r=None):
    for i in range(4):
        try: return urllib.request.urlopen(urllib.request.Request(u,headers={"Range":r} if r else {}),timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code==404: return None
        except Exception: pass
        time.sleep(1+2*i)
def celda(v,ni,lat,lon,ref=None):
    j0,i0=round((90-lat)*4),round((lon%360)*4)
    for d in range(3):
        c=[((j-j0)**2+(i-i0)**2,j,i) for j in range(j0-d,j0+d+1) for i in range(i0-d,i0+d+1) if v[j*ni+i]<9000]
        if c: return min(c)[1:]
CEL={}
def uno(t):
    dia,f=t; u=f"{B}/gfs.{dia:%Y%m%d}/00/wave/gridded/gfswave.t00z.global.0p25.f{f:03d}.grib2"; ix=get(u+".idx")
    if not ix: return None
    L=[x.split(":") for x in ix.decode().strip().split("\n")]; k0=[k for k,x in enumerate(L) if x[3] in Q or x[3]=="HTSGW"]
    if f==0 and dia==dt.date(2026,4,8): print([(x[3],x[4]) for x in L])
    out={p:{} for p in P}
    for k in sorted(k0,key=lambda k:L[k][3]!="HTSGW"):
        n=L[k][3]+("" if "sequence" not in L[k][4] else L[k][4][0]); fin=int(L[k+1][1])-1 if k+1<len(L) else ""
        b=get(u,f"bytes={L[k][1]}-{fin}")
        if not b: return None
        h=ec.codes_new_from_message(b); ec.codes_set(h,"missingValue",9999); v=ec.codes_get_values(h); ni=ec.codes_get(h,"Ni"); ec.codes_release(h)
        for p,c in P.items():
            if n=="HTSGW": CEL.setdefault(p,celda(v,ni,*c))        # celda de mar fija por puerto
            if p in CEL: x=float(v[CEL[p][0]*ni+CEL[p][1]]); out[p][n]=round(x,2) if x<9000 else None
    return [f"{dia:%Y-%m-%d}",f,out]
T=[]; d=dt.date(2026,4,1)
while d<=dt.date(2026,12,23): T+=[(d,f) for f in(0,6,12,18)]+[(d,24*l+h) for l in(1,3,5) for h in(6,12,18,24)]; d+=dt.timedelta(1)
r=[];ini=time.time(); r.append(uno((dt.date(2026,4,8),0)))
with cf.ThreadPoolExecutor(12) as x:
    for k,o in enumerate(x.map(uno,T)):
        if o: r.append(o)
        if k%300==0: print(k,len(r),round(time.time()-ini),flush=True)
os.makedirs("datos",exist_ok=True); json.dump(r,open("datos/trenes.json","w"),separators=(",",":")); print(len(r),len(T))
