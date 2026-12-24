import os,json,requests,urllib3,numpy as np,rasterio,subprocess,zipfile,glob
from rasterio.merge import merge
urllib3.disable_warnings(); os.makedirs('out',exist_ok=True); L=open('out/log.txt','w')
def log(*a): print(*a); print(*a,file=L,flush=True)
B=(-77.25,-12.35,-76.85,-11.75)
def g(u,**k):
    try: return requests.get(u,timeout=90,headers={'User-Agent':'Mozilla/5.0'},verify=False,**k)
    except Exception as e: log(u,'ERR',str(e)[:150])
S='https://sigrid.cenepred.gob.pe/arcgis/rest/services'
f=g(S+'?f=json').json()['folders']; sv=[]
for x in f:
    r=g(f'{S}/{x}?f=json')
    try: sv+= [(s['name'],s['type']) for s in r.json().get('services',[])]
    except Exception as e: log(x,e)
log(len(sv),sv)
n=0
for name,t in sv:
    if t!='MapServer': continue
    r=g(f'{S}/{name}/MapServer/layers?f=json')
    try: ly=r.json().get('layers',[])
    except Exception: continue
    for l in ly:
        if any(w in l['name'].lower() for w in('tsunami','maremoto','inundaci')) : 
            log(name,l['id'],l['name'],l.get('geometryType'))
            if 'tsunami' in l['name'].lower() and l.get('geometryType')=='esriGeometryPolygon':
                q=g(f"{S}/{name}/MapServer/{l['id']}/query",params=dict(f='geojson',where='1=1',outFields='*',outSR=4326,geometry=','.join(map(str,B)),geometryType='esriGeometryEnvelope',inSR=4326,spatialRel='esriSpatialRelIntersects',maxAllowableOffset=0.0001))
                if q is not None: open(f'out/ts{n}.geojson','wb').write(q.content); log('  ->',n,q.status_code,len(q.content),q.text[:200]); n+=1
try:
    j=g('https://data.4tu.nl/v2/articles/21997565').json(); log('lic',j.get('license'))
    u=[x for x in j['files'] if 'South_America' in x['name']][0]; log(u['name'],u['size'])
    subprocess.run(['curl','-sL','-o','/tmp/sa.zip',u['download_url']],check=True)
    z=zipfile.ZipFile('/tmp/sa.zip'); nn=[i for i in z.namelist() if 'S12W07' in i or 'S13W07' in i]; log(nn or z.namelist()[:5])
    k=[i for i in nn if 'W077' in i or 'W078' in i]
    for i in k: z.extract(i,'/tmp/d')
    ds=[rasterio.open('/tmp/d/'+i) for i in k]; a,t=merge(ds,bounds=B); a=a[0]; log(a.shape,t,ds[0].nodata,a.min(),a.max()); np.savez_compressed('out/delta.npz',a=a.astype('f4'))
except Exception as e: log('delta ERR',repr(e))
b='https://copernicus-dem-30m.s3.amazonaws.com/Copernicus_DSM_COG_10_{0}_00_{1}_00_DEM/Copernicus_DSM_COG_10_{0}_00_{1}_00_DEM.tif'
a,t=merge([rasterio.open(b.format(s,w)) for s in('S12','S13') for w in('W077','W078')],bounds=B); np.savez_compressed('out/cop30.npz',a=a[0].astype('f4'))
