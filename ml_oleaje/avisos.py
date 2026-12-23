import json,re,datetime as dt,collections
from viejos import M,R
def fecha(d,m,ref,prox=True):
    y=ref.year; m=M.get((m or '').lower())
    if not m: # sin mes: el día más próximo desde la fecha del aviso
        for k in range(-3,25):
            x=ref+dt.timedelta(k)
            if x.day==int(d): return x
        return None
    c=[dt.date(yy,m,int(d)) for yy in(y-1,y,y+1)]
    return min(c,key=lambda x:abs((x-ref).days))
def limpia(t):
    t=re.sub(r'\s+',' ',t); t=re.sub(r'\b([a-c])\.\s*(?=Litoral)',r'\1) ',t); t=re.sub(r'\b(\d)\.(?=[A-ZÁÉ])',r'\1. ',t)
    t=re.sub(r'(?i)(?:del |al )mediod[ií]a',lambda m:'de la tarde' if m[0].lower().startswith('del') else 'la tarde',t)
    return re.sub(r'(?i)[áa]rea (?:de )?(?=\d\d ?°)','• Al sur de ',t)
sal=[];rep=collections.Counter();normal=[]
nuevos=[a for a in json.load(open('/home/claude/seguridad/t/olas.json'))['avisos'] if a['tipo']=='oleaje' and (a['valido_desde'] or '')>='2025-11']
for a in nuevos: sal.append(dict(numero=a['numero'],valido_desde=a['valido_desde'],valido_hasta=a['valido_hasta'],texto=limpia(a['texto']),cierra=True))
for e,num,_,_,a in R:
    if not e: rep['sin fecha']+=1; continue
    ref=dt.date(*e); t=limpia(a['texto'])
    if a['valido_desde']: 
        # «57-25» figura como 2-4 de enero de 2025: el número y la firma dicen que es de fines de 2025
        d,h=[dt.date.fromisoformat(a[k]) for k in('valido_desde','valido_hasta')]
        while (d-ref).days<-60: d,h=d.replace(year=d.year+1),h.replace(year=h.year+1)
        sal.append(dict(numero=num,valido_desde=str(d),valido_hasta=str(h),texto=t,cierra=True)); rep['fecha propia']+=1; continue
    if not re.search(r'c\) Litoral',t): normal.append(str(ref)); rep['condiciones normales']+=1; continue
    zonas=t[t.index('a) Litoral'):]; zonas=re.split(r' 2\. ',zonas)[0]
    ds=[fecha(d,m,ref) for d,m in re.findall(r'(?:lunes|martes|mi[eé]rcoles|jueves|viernes|s[aá]bado|domingo) (\d{1,2})(?: de (\w+))?',zonas,re.I)]
    ds=[d for d in ds if d and -4<=(d-ref).days<=16]
    h=re.search(r'(?:horizonte predictivo.{0,140}?|estar[aá]n? presentes?.{0,60}?)hasta (?:el |la )?(?:[a-záéíóúñ]+ ){0,4}?(\d{1,2})(?: del? (\w+))?',t,re.I)
    fin=fecha(*h.groups(),ref) if h else None
    if fin and not 0<=(fin-ref).days<=16: rep['fin raro']+=1; fin=None
    ini=ref if not ds or 'persist' in zonas.lower() else min(min(ds),ref+dt.timedelta(1))
    ini=max(ini,ref)
    if not fin:
        if not ds: rep['sin fin']+=1; continue
        fin2=max(ds); rep['fin = último día mencionado']+=1
    else: fin2=fin; rep['con fin']+=1
    if fin2<ini: rep['raro']+=1; continue
    sal.append(dict(numero=num or 's/n '+str(ref),valido_desde=str(ini),valido_hasta=str(fin2),texto=t,cierra=bool(fin and 'presente' in h[0].lower())))
for a in sal:
    if a['numero']=='17-26': a['valido_desde']='2026-04-29'      # el título dice mayo: error de la fuente
sal.sort(key=lambda a:a['valido_desde']); json.dump(dict(avisos=sal,normal=normal),open('avisos_todos.json','w'),ensure_ascii=False)
print(dict(rep),len(sal),sal[0]['valido_desde'],sal[-1]['valido_hasta'])
