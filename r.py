import os,requests,json; os.makedirs('out',exist_ok=True); L=open('out/log.txt','w')
def log(*a): print(*a); print(*a,file=L,flush=True)
r=requests.get('https://earthquake.usgs.gov/fdsnws/event/1/query?eventid=usp000fjta&format=geojson',timeout=60); log(r.status_code); P=r.json()['properties']['products']; log(list(P))
for k in P.get('finite-fault',[]):
    log(k['properties'])
    for n,c in k['contents'].items(): 
        if n.endswith(('.param','.fsp','.inp','.geojson')): t=requests.get(c['url'],timeout=60).text; open('out/ff_'+n.replace('/','_'),'w').write(t); log(n,len(t))
for y,m in ((1966,10),(1974,10),(2007,8)):
    u=f'https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/tsunamis/events?minYear={y}&maxYear={y}&country=PERU'
    r=requests.get(u,timeout=60); log(y,r.status_code)
    if r.ok:
        for e in r.json().get('items',[]):
            log(e.get('id'),e.get('year'),e.get('month'),e.get('eqMagnitude'),e.get('locationName'))
            q=requests.get(f"https://www.ngdc.noaa.gov/hazel/hazard-service/api/v1/tsunamis/events/{e['id']}/runups?itemsPerPage=200",timeout=60)
            if q.ok:
                for x in q.json().get('items',[]):
                    if x.get('country')=='PERU': log('  ',x.get('locationName'),x.get('runupHt'),x.get('typeMeasurementId'),x.get('firstMotion'),'viaje',x.get('travHours'),x.get('travMins'),'periodo',x.get('period'),'dist',x.get('runupHoriz'))
