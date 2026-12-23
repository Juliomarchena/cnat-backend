import io,contextlib,glob
with contextlib.redirect_stdout(io.StringIO()):
    from plazo import *
from scipy.stats import spearmanr
CE=json.load(open('/home/claude/est/cnat-backend/modelo_oleaje.json'))['celdas']
S=pd.concat([pd.DataFrame(json.load(open(f)),columns=['s','la','lo','H']).assign(sat=f.split('/')[-1][:-5]) for f in glob.glob('gfs/sat/*.json')]); S=S[(S.H>.2)&(S.H<12)]
P=list(CE); a=np.array([CE[p] for p in P]); 
d=np.stack([np.hypot((S.la.values-x[0])*111,(S.lo.values-x[1])*111*np.cos(np.radians(x[0]))) for x in a],1); S['p']=[P[i] for i in d.argmin(1)]; S['km']=d.min(1); S=S[S.km<=100]
S['v']=pd.to_datetime(S.s,unit='s'); S['pasada']=S.sat+S.p+(S.s//600).astype(str)
o=S.groupby(['pasada','p','sat']).agg(H=('H','median'),n=('H','size'),v=('v','median'),km=('km','min')).reset_index(); o=o[o.n>=5]
o['t']=(o.v-pd.Timedelta(hours=5)).dt.floor('6h')
print('pasadas útiles a menos de 100 km:',len(o),o.groupby('p').size().to_dict())
g=q.set_index(['l','p','t']).H; g=g[~g.index.duplicated()]
for l in(0,1,3,5): o[f'g{l}']=g.reindex(pd.MultiIndex.from_arrays([[l]*len(o),o.p,o.t])).values
k=(o.H/o.g0).groupby(o.p).median(); print('satélite/modelo NOAA por puerto',k.round(2).to_dict())
o['nor']=N.reindex(pd.MultiIndex.from_arrays([o.p,o.t.dt.month])).values*o.p.map(k); o['rs']=o.H/o.nor
Zi={p:z for z,ps in Zs.items() for p in ps}; o['zona']=o.p.map(Zi)
for l in(0,1,3,5): o[f'r{l}']=o[f'g{l}']*o.p.map(k)/o.nor
print('modelo NOAA contra satélite: corr / error medio (m)'); 
for l in(0,1,3,5): m=o[f'g{l}'].notna(); e=(o.g0*0+o[f'g{l}']*o.p.map(k)-o.H)[m]; print(' plazo',l,round(np.corrcoef(o[f'r{l}'][m],o.rs[m])[0,1],3),round(e.abs().mean(),3),m.sum())
# por zona y tramo
T=o.groupby(['zona','t']).agg(rs=('rs','median'),r0=('r0','median'),r5=('r5','median'),n=('rs','size')).reset_index()
T=T.merge(D[['zona','t','y','aviso']],on=['zona','t']); print('tramos con satélite y aviso de la Marina:',len(T)); T.to_pickle('T.pkl'); o.to_pickle('o.pkl')
print(T.groupby('y').rs.describe().round(2).to_string())
R1=corre('2025-10-01','2027-01-01'); v=R1[(5,'modelo')][['zona','t','p']]; U=T.merge(v,on=['zona','t'])
def strict(r): return np.digitize(r,[1.15,1.5,2.0])
print('periodo oct25-dic26, tramos',len(U)); print('Spearman con ola medida: Marina',round(spearmanr(U.y,U.rs)[0],3),'modelo 5d',round(spearmanr(U.p,U.rs)[0],3),'NOAA 5d cruda',round(spearmanr(U.r5,U.rs,nan_policy='omit')[0],3))
rg=np.random.default_rng(1);w=U.t.dt.to_period('W').astype(str).values;u=np.unique(w);ix={a:np.where(w==a)[0] for a in u};B=[]
for _ in range(1000):
    i=np.concatenate([ix[a] for a in rg.choice(u,len(u))]);x=U.iloc[i];B.append(spearmanr(x.p,x.rs)[0]-spearmanr(x.y,x.rs)[0])
print('dif modelo-Marina IC95',np.percentile(B,[2.5,97.5]).round(3))
U['m']=strict(U.rs); print('según definición de la Marina (1.15/1.5/2 veces lo normal): real',U.m.value_counts().sort_index().to_dict())
for n,c in(('Marina','y'),('modelo 5d','p'),('NOAA 5d con la definición',None)):
    p=U[c] if c else pd.Series(strict(U.r5),index=U.index); z=med(U.m,p); print(f"{n:26}",{a:round(float(z[a]),3) for a in('igual','cerca','kappa','mae')},'exagera',round(float((p>U.m).mean()),2),'se queda corto',round(float((p<U.m).mean()),2))
for z in Zs: x=U[U.zona==z]; print(z,len(x),'Marina',round(spearmanr(x.y,x.rs)[0],2),'modelo',round(spearmanr(x.p,x.rs)[0],2))
print('ULTIMOS DIAS'); x=o[o.t>='2026-12-20'].sort_values('t'); print(x[['zona','p','sat','v','H','rs','r0','km']].round(2).to_string(index=False))
