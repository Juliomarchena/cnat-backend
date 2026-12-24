import urllib.request,urllib.parse,xml.etree.ElementTree as E,json,os,time
from email.utils import parsedate_to_datetime as P
Q=['oleaje inunda','oleaje mar ingresó viviendas','mar se salió','mar invade calles oleaje','oleaje anómalo daños malecón','oleaje embarcaciones chalanas','oleaje San Andrés Pisco','oleaje Colán Paita','oleaje La Punta Callao','oleaje Chimbote Tortugas','oleaje Huanchaco Salaverry','oleaje Chancay','oleaje Matarani Mollendo Camaná','oleaje Marcona']
os.makedirs('/tmp/s'); o={}; est=[]
for r in ('when:2d','after:2026-12-10 before:2026-12-18','after:2026-11-20 before:2026-11-29','after:2026-10-28 before:2026-11-03','after:2026-06-06 before:2026-06-12'):
    for q in Q:
        u='https://news.google.com/rss/search?'+urllib.parse.urlencode({'q':f'{q} {r}','hl':'es-419','gl':'PE','ceid':'PE:es-419'})
        try:
            b=urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'OceanWatch-CNAT/1.0'}),timeout=30).read(); it=E.fromstring(b).findall('.//item'); est.append((r,q,len(it)))
            for i in it: o[i.findtext('link')]=(P(i.findtext('pubDate')).isoformat(),i.findtext('title'),i.findtext('source'),r)
        except Exception as e: est.append((r,q,repr(e)[:80]))
        time.sleep(1)
json.dump({'est':est,'n':list(o.values())},open('/tmp/s/n.json','w'),ensure_ascii=False)
for k,u in {'correo':'https://diariocorreo.pe/arcio/rss/','rpp':'https://rpp.pe/rss','andina':'https://andina.pe/agencia/rss.aspx','opinion_ica':'https://diariolaopinion.pe/feed/','chimbote':'https://diariodechimbote.com/feed/'}.items():
    try: b=urllib.request.urlopen(urllib.request.Request(u,headers={'User-Agent':'OceanWatch-CNAT/1.0'}),timeout=30).read(); print(k,len(b),b.count(b'<item'))
    except Exception as e: print(k,repr(e)[:90])
