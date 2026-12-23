import warnings;warnings.filterwarnings('ignore')
import numpy as np,pandas as pd,itertools
from sklearn.metrics import cohen_kappa_score as K
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.ensemble import RandomForestRegressor,HistGradientBoostingRegressor,ExtraTreesRegressor
D=pd.read_pickle('d.pkl').sort_values('t').reset_index(drop=True); D['y']=D.y.clip(upper=3)
Z=['z_norte','z_centro','z_sur']
base=['r','rmax','T','e','r_max','e_max','T_max','r_d','T_d']; lag=[f'{c}_{k:+d}' for c in 'rTe' for k in(-4,-2,-1,1,2,4)]
cm=base+lag+Z; ww=cm
def cortes(p,y):
    best=None; q=np.unique(np.quantile(p,np.linspace(.2,.995,45)))
    c=[np.quantile(p,1-(y>=k).mean()) for k in(1,2,3)]
    for _ in range(3):
        for i in range(3):
            v=[(K(y,np.digitize(p,sorted(c[:i]+[x]+c[i+1:])),weights='quadratic'),x) for x in q if (i==0 or x>=c[i-1]) and (i==2 or x<=c[i+1])]
            if v: c[i]=max(v)[1]
    return c
class M:
    def __init__(s,f,cols): s.f,s.cols=f,cols
    def fit(s,d):
        # cortes con predicciones fuera de muestra por bloques de tiempo
        b=pd.qcut(d.t.rank(method='first'),5,labels=False).values; p=np.zeros(len(d))
        for k in range(5): p[b==k]=s.f().fit(d[s.cols][b!=k],d.y[b!=k]).predict(d[s.cols][b==k])
        s.c=cortes(p,d.y.values); s.m=s.f().fit(d[s.cols],d.y); return s
    def score(s,d): return s.m.predict(d[s.cols])
    def predict(s,d): return np.digitize(s.score(d),s.c)
class Fija:
    def fit(s,d): return s
    def predict(s,d): return np.digitize(d.r,[1.15,1.5,2])
class Cal:
    def __init__(s,zona=False): s.z=zona
    def fit(s,d): s.c={z:cortes(g.r.values,g.y.values) for z,g in d.groupby('zona')} if s.z else cortes(d.r.values,d.y.values); return s
    def predict(s,d):
        if not s.z: return np.digitize(d.r,s.c)
        o=pd.Series(0,index=d.index)
        for z,g in d.groupby('zona'): o[g.index]=np.digitize(g.r,s.c[z])
        return o.values
rid=lambda:make_pipeline(SimpleImputer(),StandardScaler(),Ridge(30))
rf=lambda:make_pipeline(SimpleImputer(),RandomForestRegressor(200,min_samples_leaf=20,max_features=.4,n_jobs=-1,random_state=1))
et=lambda:make_pipeline(SimpleImputer(),ExtraTreesRegressor(200,min_samples_leaf=20,max_features=.5,n_jobs=-1,random_state=1))
gb=lambda:HistGradientBoostingRegressor(max_depth=3,learning_rate=.04,max_iter=150,min_samples_leaf=60,l2_regularization=5,random_state=1)
MOD={'regla fija 1.15':Fija,'cortes calibrados':Cal,'calibrados por zona':lambda:Cal(True),'lineal cop':lambda:M(rid,cm),'bosque cop':lambda:M(rf,cm),'extra cop':lambda:M(et,cm),'boost cop':lambda:M(gb,cm),'lineal cop+ww3':lambda:M(rid,ww),'bosque cop+ww3':lambda:M(rf,ww)}
def med(y,p):
    y,p=np.asarray(y),np.asarray(p); a,b=y>=2,p>=2
    return dict(igual=(y==p).mean(),cerca=(abs(y-p)<=1).mean(),kappa=K(y,p,weights='quadratic'),mae=abs(y-p).mean(),detecta=(a&b).sum()/max(a.sum(),1),falsas=(b&~a).sum()/max(b.sum(),1),debajo=(p<y).mean(),n=len(y))
def adelante(D,ini,fin,mods,paso='MS'):
    F=pd.date_range(ini,fin,freq=paso); R={k:[] for k in mods}
    for a,b in zip(F[:-1],F[1:]):
        tr=D[D.t<a-pd.Timedelta(days=7)]; te=D[(D.t>=a)&(D.t<b)]
        for k in mods: R[k].append(pd.DataFrame({'t':te.t,'zona':te.zona,'y':te.y,'p':mods[k]().fit(tr).predict(te)}))
    return {k:pd.concat(v) for k,v in R.items()}
if __name__=='__main__':
    R=adelante(D,'2026-04-01','2026-10-01',MOD); print('DESARROLLO abr-set, mes a mes hacia adelante'); print(pd.DataFrame({k:med(v.y,v.p) for k,v in R.items()}).T.round(3).to_string())
