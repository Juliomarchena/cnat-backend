import os,requests,time; os.makedirs('out',exist_ok=True)
q='''[out:json][timeout:120][bbox:-12.35,-77.25,-11.75,-76.85];(nwr[emergency=assembly_point];nwr[evacuation_route];nwr["hazard"="tsunami"];nwr["tsunami"];nwr["emergency"="evacuation_site"];nwr["information"="evacuation_plan"];relation[type=evacuation];nwr["name"~"vacuaci|tsunami",i];);out tags center;'''
for u in ('https://overpass-api.de/api/interpreter','https://overpass.kumi.systems/api/interpreter'):
    try:
        r=requests.post(u,data={'data':q},timeout=150,headers={'User-Agent':'oceanwatch'}); print(r.status_code)
        if r.ok: open('out/log.txt','w').write(r.text); break
    except Exception as e: print(e)
