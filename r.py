import os,requests,time; os.makedirs('out',exist_ok=True); L=open('out/log.txt','w')
def log(*a): print(*a); print(*a,file=L,flush=True)
q='[(-12.5):1:(-11.6)][(-77.6):1:(-76.8)]'
def baja(n,us):
    for k in range(4):
        for u in us:
            try:
                r=requests.get(u,timeout=200); log(n,r.status_code,len(r.content),u[:60])
                if r.ok and len(r.text)>1e5: open(f'out/{n}.csv','w').write(r.text); return
            except Exception as e: log(n,str(e)[:100])
        time.sleep(20)
S=['https://coastwatch.pfeg.noaa.gov/erddap/griddap/','https://upwell.pfeg.noaa.gov/erddap/griddap/','https://polarwatch.noaa.gov/erddap/griddap/']
baja('reg',[s+'GEBCO_2020.csv?elevation[(-18):4:(-6)][(-84):4:(-74)]' for s in S])
baja('sen',[s+'GEBCO_2020.csv?elevation[(37.9):1:(38.4)][(140.7):1:(141.7)]' for s in S])
