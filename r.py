import os,requests; os.makedirs('out',exist_ok=True); L=open('out/log.txt','w')
def log(*a): print(*a); print(*a,file=L,flush=True)
q='[(-12.5):1:(-11.6)][(-77.6):1:(-76.8)]'
for n,u in {'gebco':f'https://coastwatch.pfeg.noaa.gov/erddap/griddap/GEBCO_2020.csv?elevation{q}','etopo':f'https://oceanwatch.pifsc.noaa.gov/erddap/griddap/ETOPO_2022_v1_15s.csv?z{q}','sen':'https://coastwatch.pfeg.noaa.gov/erddap/griddap/GEBCO_2020.csv?elevation[(37.9):1:(38.4)][(140.7):1:(141.7)]'}.items():
    try:
        r=requests.get(u,timeout=200); log(n,r.status_code,len(r.content),r.text[:200]); 
        if r.ok: open(f'out/{n}.csv','w').write(r.text)
    except Exception as e: log(n,e)
