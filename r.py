import os,json,requests,numpy as np,rasterio
from rasterio.merge import merge
os.makedirs('out',exist_ok=True); L=open('out/log.txt','w')
def log(*a): print(*a); print(*a,file=L,flush=True)
B=(-77.25,-12.35,-76.85,-11.75)
def corta(us,n):
    try:
        ds=[rasterio.open(u) for u in us]; a,t=merge(ds,bounds=B); a=a[0]; log(n,a.shape,t,a.min(),a.max()); np.savez_compressed(f'out/{n}.npz',a=a.astype('f4'),t=np.array(t)[:6])
    except Exception as e: log(n,'ERR',e)
b='https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{0}_00_{1}_00_DEM/Copernicus_DSM_COG_10_{0}_00_{1}_00_DEM.tif'
corta([b.format(s,w) for s in('S12','S13') for w in('W077','W078')],'cop30')
def g(u,**k):
    try:
        r=requests.get(u,timeout=60,headers={'User-Agent':'Mozilla/5.0'},verify=False,**k); log(u,r.status_code,len(r.content)); return r
    except Exception as e: log(u,'ERR',str(e)[:150])
# DeltaDTM (relieve sin edificios)
for u in ['https://data.4tu.nl/v2/articles/21997565','https://api.figshare.com/v2/articles/21997565','https://data.4tu.nl/v2/articles/1da2e70f-6c4d-4b03-86bd-b53e789cc629','https://data.4tu.nl/v2/articles/search?search_for=DeltaDTM']:
    r=g(u)
    if r is not None and r.ok:
        log(r.text[:3000])
# capas de tsunami de CENEPRED / DHN
for u in ['https://sigrid.cenepred.gob.pe/arcgis/rest/services?f=json','https://sigrid.cenepred.gob.pe/sigridv3/','https://sigrid.cenepred.gob.pe/arcgis/rest/services/Cartografia_Peligros/MapServer?f=json','https://www.dhn.mil.pe/cartas-inundacion','https://geoportal.dhn.mil.pe/','https://ide.igp.gob.pe/arcgis/rest/services?f=json']:
    r=g(u)
    if r is not None and r.ok: log(r.text[:2500])
