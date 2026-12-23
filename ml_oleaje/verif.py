import io,contextlib
with contextlib.redirect_stdout(io.StringIO()): 
    from plazo import *
a=q.set_index(['p','t','l']).H.unstack(); a=a[a.index.get_level_values(1)>='2025-01-08'].dropna()
for l in(1,3,5): e=a[l]-a[0]; print(l,'dif media abs m',e.abs().mean().round(3),'sesgo',e.mean().round(3),'corr',np.corrcoef(a[l],a[0])[0,1].round(3),'corr del cambio a 5 días previos',np.corrcoef(a[l]-a[0].groupby(level=0).shift(20).fillna(0),a[0]-a[0].groupby(level=0).shift(20).fillna(0))[0,1].round(3))
print('persistencia 5 días corr',a[0].groupby(level=0).apply(lambda s:np.corrcoef(s[20:],s.shift(20)[20:])[0,1]).mean().round(3))
# anticipación: primer tramo moderado+ de cada aviso frente a la fecha en que se firmó
import re,datetime as dt; from viejos import M as ME
A={x['numero']:x for x in json.load(open('avisos_todos.json'))['avisos']}
def firma(t):
    m=[(int(y),ME[k.lower()],int(d)) for d,k,y in re.findall(r'(\d{1,2}) (?:de )?(\w+),?(?: del?)? (20\d\d)',t) if k.lower() in ME]; return pd.Timestamp(dt.date(*m[-1])) if m else None
R1=corre('2025-10-01','2027-01-01'); v=R1[(5,'modelo')]; o=[]
for (n,z),g in v[v.aviso!=''].groupby(['aviso','zona']):
    m=g[g.y>=2]; f=firma(A[n]['texto']) if n in A else None
    if len(m) and f is not None and -1<=(m.t.min()-f).days<20: o.append((n,z,(m.t.min().normalize()-f).days,(g.p>=2).any(), (g[(g.t>=m.t.min()-pd.Timedelta(days=1))&(g.t<=m.t.min()+pd.Timedelta(days=1))].p>=2).any()))
o=pd.DataFrame(o,columns=['n','z','dias','det','det1']); print(len(o),'anticipación de la Marina (días):',o.dias.describe().round(1).to_dict()); print('con menos de 5 días:',(o.dias<5).sum(),'detectados a 5 días:',o[o.dias<5].det.sum(),'y con inicio ±1 día:',o[o.dias<5].det1.sum())
# marcados moderado+ en días sin aviso o ligero, por episodio
# prueba de azar: mover los pronósticos 30 días
w=v.sort_values(['zona','t']).copy(); w['p']=w.groupby('zona').p.shift(120); w=w.dropna(); print('kappa con pronóstico corrido un mes',round(med(w.y,w.p.astype(int))['kappa'],3),'real',round(med(v.y,v.p)['kappa'],3))
# intervalo por semanas
s=v.t.dt.to_period('W').astype(str).values;u=np.unique(s);ix={k:np.where(s==k)[0] for k in u};g=np.random.default_rng(1);y,p=v.y.values,v.p.values;b=R1[(5,'regla simple')].p.values
B=[]
for _ in range(500):
    i=np.concatenate([ix[k] for k in g.choice(u,len(u))]); B.append((med(y[i],p[i])['igual'],med(y[i],p[i])['kappa'],med(y[i],p[i])['kappa']-med(y[i],b[i])['kappa']))
print('IC95 igual,kappa,mejora',np.percentile(B,[2.5,97.5],axis=0).round(2).tolist()); print({k:round(float(x),3) for k,x in med(y,p).items()})
z=v[v.aviso!=''].groupby(['aviso','zona'])[['y','p']].max(); print('mod+',(z.y>=2).sum(),((z.y>=2)&(z.p>=2)).sum(),'fuertes',(z.y==3).sum(),'marcados fuerte',((z.y==3)&(z.p==3)).sum(),'al menos moderado',((z.y==3)&(z.p>=2)).sum(),'falsos',((z.y<2)&(z.p>=2)).sum(),'de',(z.y<2).sum(),'mod+ marcados',(z.p>=2).sum())
f=M(rid,S1).fit(E[0]); sc,rr=f.m[1],f.m[2]; json.dump(dict(coef=dict(zip(S1,(rr.coef_/sc.scale_).round(4).tolist())),b=round(float(rr.intercept_-(rr.coef_*sc.mean_/sc.scale_).sum()),4),cortes=[round(float(c),4) for c in f.c],normal={k:g.droplevel(0).round(3).to_dict() for k,g in N.groupby(level=0)}),open('modelo_gfs_v1.json','w')); print(open('modelo_gfs_v1.json').read()[:300])
