import os,requests,json,time; os.makedirs('out',exist_ok=True); L=open('out/log.txt','w')
UA={'User-Agent':'mapa-vista-previa/1.0'}
q='[out:json][timeout:90];(nwr["addr:housenumber"](-12.081,-77.174,-12.062,-77.150);way[highway][name](-12.081,-77.174,-12.062,-77.150);nwr[name~"Escuela Naval",i](-12.081,-77.174,-12.062,-77.150););out tags geom;'
for u in ('https://overpass-api.de/api/interpreter','https://overpass.kumi.systems/api/interpreter'):
    try:
        r=requests.post(u,data={'data':q},timeout=120,headers=UA)
        if r.ok: open('out/osm.json','w').write(r.text); L.write('ok\n'); break
        L.write(f'{r.status_code}\n')
    except Exception as e: L.write(str(e)+'\n')
A=['Saenz Peña 275','Saenz Peña 285','Saenz Peña 400','Larco 151','Arrieta 295','Arrieta 320','Arrieta 492','Bolognesi 508','Bolognesi 100','Bolognesi 1100','Teniente Palacios 375','Ferre 460','Figueredo 470','More 496','Tarapaca 155','Tarapaca 288','Elias Aguirre 155']
for a in A:
    r=requests.get('https://nominatim.openstreetmap.org/search',params=dict(q=a+', La Punta, Callao, Peru',format='json',limit=2,viewbox='-77.174,-12.062,-77.150,-12.081',bounded=1),headers=UA,timeout=60)
    L.write(a+' '+json.dumps([(x['lat'],x['lon'],x['display_name'][:80],x['type']) for x in (r.json() if r.ok else [])],ensure_ascii=False)+'\n'); time.sleep(1.2)
