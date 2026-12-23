import numpy as np,pandas as pd,warnings;warnings.filterwarnings('ignore')
from sklearn.linear_model import Ridge
from sklearn.ensemble import HistGradientBoostingRegressor as HG
from sklearn.metrics import cohen_kappa_score as K
from scipy.stats import spearmanr
o=pd.read_pickle('o.pkl'); import json
g=json.load(open('gfs/gfs.json')); r=[]
for d,f,p in g:
    v=pd.Timestamp(d)+pd.Timedelta(hours=f); l=0 if f<=18 else (f-1)//24; t=(v-pd.Timedelta(hours=5)).floor('6h')
    for k,(H,T,A) in p.items(): r.append((l,k,t,T,A))
w=pd.DataFrame(r,columns=['l','p','t','T','A']).drop_duplicates(['l','p','t']).set_index(['l','p','t'])
o=o.sort_values('t').reset_index(drop=True); base=o.nor/o.p.map((o.H/o.g0).groupby(o.p).median())  # normal del modelo, sin calibrar
O=[]
for l in(0,1,3,5):
    x=o[['p','zona','t','H','sat','km','aviso' if 'aviso' in o else 'n']].copy(); x['G']=o[f'g{l}'].values; x['nm']=base.values; j=w.reindex(pd.MultiIndex.from_arrays([[l]*len(o),o.p,o.t])); x['T']=j['T'].values; A=np.radians(j['A'].values.astype(float)); x['s']=np.sin(A); x['c']=np.cos(A); x['l']=l; O.append(x)
O=pd.concat(O).dropna(subset=['G','T','s'])
F=pd.date_range('2025-10-01','2027-01-01',freq='MS'); pu=sorted(O.p.unique())
def X(x): return np.column_stack([np.log(x.G),x['T']/10,x.s,x.c,np.log(x.G)*x['T']/10]+[(x.p==p).astype(float) for p in pu])
S=[]
for a,b in zip(F[:-1],F[1:]):
    tr=O[(O.t<a-pd.Timedelta(days=7))]; t0=tr[tr.l==0]; k=(t0.H/t0.G).groupby(t0.p).median()
    te=O[(O.t>=a)&(O.t<b)].copy(); te['nor']=te.nm*te.p.map(k); te['cal']=te.G*te.p.map(k)
    m=Ridge(3).fit(X(tr),np.log(tr.H)); te['ml']=np.exp(m.predict(X(te)))
    h=HG(max_depth=4,learning_rate=.05,max_iter=150,min_samples_leaf=80).fit(X(tr),np.log(tr.H)); te['gb']=np.exp(h.predict(X(te))); S.append(te)
S=pd.concat(S); 
for l in(1,3,5):
    x=S[S.l==l]; print('plazo',l,len(x),'normal',round((x.nor-x.H).abs().mean(),3),{c:(round((x[c]-x.H).abs().mean(),3),round(float((x[c]-x.H).mean()),3),round(np.corrcoef(x[c]/x.nor,x.H/x.nor)[0,1],3)) for c in('cal','ml','gb')})
T=pd.read_pickle('T.pkl'); x=S[S.l==5].copy()
for c in('H','cal','ml','gb'): x['r_'+c]=x[c]/x.nor
Z=x.groupby(['zona','t'])[['r_H','r_cal','r_ml','r_gb']].median().reset_index().merge(T[['zona','t','y','aviso']],on=['zona','t']); print('tramos',len(Z),Z.t.min(),Z.t.max())
cl=lambda r:np.digitize(r,[1.15,1.5,2]); y=cl(Z.r_H)
def f(n,p,s): 
    d=(y>=1); e=(p>=1); d2=Z.r_H>=1.3; print(f"{n:16}",'igual',round((p==y).mean(),3),'kappa',round(K(y,p,weights='quadratic'),3),'spearman',round(spearmanr(s,Z.r_H)[0],3),'| anómalo: detecta',round((d&e).sum()/d.sum(),2),'falsas',round((e&~d).sum()/max(e.sum(),1),2),'| ≥1.5:',int((y>=2).sum()),'marca ≥mod',int(((y>=2)&(p>=2)).sum()),'marca algo',int(((y>=2)&(p>=1)).sum()),'mod marcados',int((p>=2).sum()))
f('Marina',Z.y.values,Z.y)
for c in('r_cal','r_ml','r_gb'): f(c,cl(Z[c]),Z[c])
# sensibilidad al límite de «ligero»
for u in(1.05,1.1,1.2,1.25):
    yy=np.digitize(Z.r_H,[u,1.5,2]); print(u,'Marina',round((Z.y==yy).mean(),2),'nuestro',round((np.digitize(Z.r_ml,[u,1.5,2])==yy).mean(),2))
print('ola medida cuando la Marina avisó moderado o más: veces lo normal',Z[Z.y>=2].r_H.quantile([.1,.5,.9]).round(2).to_dict(),'n',(Z.y>=2).sum())
Z.to_pickle('Z.pkl')
