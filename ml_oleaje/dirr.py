import io,contextlib
with contextlib.redirect_stdout(io.StringIO()):
    from plazo import *
rr=[]
for d,f,p in sys_p:
    v=pd.Timestamp(d)+pd.Timedelta(hours=f); l=0 if f<=18 else (f-1)//24; t=(v-pd.Timedelta(hours=5)).floor('6h')
    for k,(H,T,A) in p.items():
        if H is not None and A is not None: rr.append((l,k,t,np.cos(np.radians(A-315)),np.cos(np.radians(A-215))))
w=pd.DataFrame(rr,columns=['l','p','t','nw','sw']); 
G={}
for l in E:
    o=[]
    for z,ps in Zs.items():
        x=w[(w.l==l)&w.p.isin(ps)].groupby('t')[['nw','sw']].median().sort_index(); x=x.reindex(pd.date_range(x.index.min(),x.index.max(),freq='6h')); x['nw_m']=x.nw.rolling(9,center=True,min_periods=3).max(); x['zona']=z; o.append(x.rename_axis('t').reset_index())
    e=E[l].merge(pd.concat(o),on=['zona','t'],how='left'); e[['nw','sw','nw_m']]=e[['nw','sw','nw_m']].fillna(0)
    e['NW']=(e.nw>.5).astype(int); e['r_NW']=e.r*e.NW; e['T_NW']=e['T']*e.NW; e['NW_m']=(e.nw_m>.5).astype(int)
    for z in Zs: e['NW_'+z]=e.NW_m*e['z_'+z]; e['r_'+z]=e.r*e['z_'+z]; e['T_'+z]=e['T']*e['z_'+z]
    G[l]=e
txt={a['numero']:a['texto'] for a in json.load(open('avisos_todos.json'))['avisos']}
import re
def nor(n,z):
    m=re.search(r'Litoral '+z.capitalize()+r'(.*?)(?=[a-c]\) Litoral| 2\. |$)',txt.get(n,'')); return 'noroeste' in m[1] if m else False
F=pd.date_range('2025-10-01','2027-01-01',freq='MS')
C={'actual':S1,'+NW':S1+['NW','r_NW'],'+NW zona':S1+['NW_norte','NW_centro','NW_sur','r_NW'],'+NW zona+T':S1+['NW_norte','NW_centro','NW_sur','r_NW','T_NW'],'todo':S1+['NW_norte','NW_centro','NW_sur','r_NW','T_NW','r_norte','r_sur','T_norte','T_sur']}
print('aviso NW: dir media del modelo', G[0].groupby('zona').NW.mean().round(2).to_dict())
for n,c in C.items():
    o=[]
    for a,b in zip(F[:-1],F[1:]):
        x=G[5][(G[5].t>=a)&(G[5].t<b)]; o.append(x[['t','zona','y','aviso']].assign(p=M(rid,c).fit(G[0][G[0].t<a-pd.Timedelta(days=7)]).predict(x)))
    v=pd.concat(o); g=v[v.aviso!=''].groupby(['aviso','zona'])[['y','p']].max().reset_index(); g['nw']=[nor(a,z) for a,z in zip(g.aviso,g.zona)]
    m=med(v.y,v.p); print(f"{n:12}",{k:round(float(m[k]),3) for k in('igual','kappa','detecta','falsas')},'episodios',((g.y>=2)&(g.p>=2)).sum(),'/',(g.y>=2).sum(),'falsos',((g.y<2)&(g.p>=2)).sum(),'| del noroeste',((g.y>=2)&(g.p>=2)&g.nw).sum(),'/',((g.y>=2)&g.nw).sum(),'falsos',((g.y<2)&(g.p>=2)&g.nw).sum(),'/',((g.y<2)&g.nw).sum(),'| fuerte exacto',((g.y==3)&(g.p==3)).sum())
