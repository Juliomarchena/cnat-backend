import json,sys,datetime as dt,numpy as np,pandas as pd
sys.path.insert(0,'/home/claude/cmp/cnat-backend')
from olas_comparacion import *
N={p:{x['mes']:x['normal_m'] for x in json.load(open('/home/claude/prueba/normal_cmems.json')) if x['station_code']==p} for p in CELDAS}
S=json.load(open('/home/claude/prueba/normal.json')); 
for p,s in json.load(open('/home/claude/prueba/serie.json')).items(): S[p].update(s)
q=pd.DataFrame([(p,h,v[0],v[1]) for p,s in S.items() for h,v in s.items()],columns=['p','h','H','T'])
q['l']=pd.to_datetime(q.h,format='%Y-%m-%dT%H')-pd.Timedelta(hours=5); q['t']=q.l.dt.floor('6h'); q['r']=q.H/[N[p][m] for p,m in zip(q.p,q.l.dt.month)]
q=q.groupby(['p','t'])[['r','H','T']].mean().reset_index()
A=json.load(open('avisos_todos.json')); L=json.load(open('dhn.json'))
# días sin aviso que valen «sin oleaje»: solo si el aviso anterior decía hasta cuándo, o si hubo comunicado de normalidad
av=sorted(A['avisos'],key=lambda a:a['valido_desde']); cero=set(A['normal']); D1=dt.timedelta(1)
fin=dt.date(2023,1,1);cierra=False
for a in av:
    d,h=map(dt.date.fromisoformat,(a['valido_desde'],a['valido_hasta']))
    if cierra and d>fin:
        x=fin+D1
        while x<d: cero.add(str(x)); x+=D1
    if h>=fin: fin,cierra=h,a['cierra']
cero-={'2026-02-22'}
out=[]
for z,ps in ZONAS.items():
    g=q[q.p.isin(ps)].groupby('t'); f=pd.DataFrame({'r':g.r.median(),'rmax':g.r.max(),'T':g['T'].median(),'n':g.size()}); f=f[f.n==len(ps)]
    f['e']=f.r**2*f['T']/13; f=f.reindex(pd.date_range(f.index.min(),f.index.max(),freq='6h'))
    for c in('r','T','e'):
        for k in(-4,-2,-1,1,2,4): f[f'{c}_{k:+d}']=f[c].shift(-k)
        f[c+'_max']=f[c].rolling(9,center=True,min_periods=5).max(); f[c+'_d']=f[c].shift(-2)-f[c].shift(2)
    for y in ZONAS: f['z_'+y]=int(y==z); f['r_'+y]=f.r*(y==z)
    f['zona']=z; out.append(f)
D=pd.concat(out).rename_axis('t').reset_index(); dia=D.t.dt.date.astype(str)
k=[f"{z}|{d}|{t.hour//6}" for z,d,t in zip(D.zona,dia,D.t)]
D['y']=[ (L[x] or {}).get('v',np.nan) if x in L else (0 if d in cero else np.nan) for x,d in zip(k,dia)]
D['aviso']=[(L.get(x) or {}).get('aviso','') for x in k]
D=D[(D.t>='2023-12-30')&(D.t<'2026-12-22')&D.r.notna()&D.y.notna()].copy(); D['y']=D.y.astype(int).clip(upper=3); D.to_pickle('d.pkl')
print(len(D),D.aviso.nunique()-1,D.y.value_counts().sort_index().to_dict()); print(D.groupby('y').r.describe().round(2).to_string()); print(pd.crosstab(D.t.dt.to_period('Q'),D.y).to_string())
