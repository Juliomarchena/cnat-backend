import json,re,datetime as dt
A=[a for a in json.load(open('/home/claude/seguridad/t/olas.json'))['avisos'] if a['tipo']=='oleaje' and (a['valido_desde'] or '')<'2025-11']
M={m:i+1 for i,m in enumerate('enero febrero marzo abril mayo junio julio agosto setiembre octubre noviembre diciembre'.split())};M['septiembre']=9
R=[]
for a in A:
    t=re.sub(r'\s+',' ',a['texto'] or '')
    e=[(int(y),M[m.lower()],int(d)) for d,m,y in re.findall(r'(\d{1,2}) (?:de )?(\w+),?(?: del?)? (20\d\d)',t) if m.lower() in M]
    s=re.search(r'(?:2\. )?Est[oe]s? oleajes?.{0,260}',t); s=s[0] if s else ''
    h=re.search(r'hasta (?:el |la )?(?:[a-záéíóúñ]+ ){0,4}?(\d{1,2})(?: del? (?:presente mes|(\w+)))?',s,re.I)
    R.append((e[-1] if e else None,a['numero'],h.groups() if h else None,s[:130],a))
if __name__=='__main__':
    for r in sorted(R,key=lambda r:r[0] or (0,)): print(r[0],r[1],r[2],'' if r[2] and r[2][1] else r[3])
