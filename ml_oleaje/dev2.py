from modelo import *
from sklearn.linear_model import LogisticRegression
S1=['r','r_max','T']+Z; S2=['r','r_-2','r_+2','r_max','rmax','T','T_max','e']+Z; S3=S2+['r_norte','r_centro','r_sur']
class Ord:   # logística acumulada: P(y>=k) para k=1,2,3
    def __init__(s,c,C=.3): s.c,s.C=c,C
    def fit(s,d):
        s.m=[make_pipeline(SimpleImputer(),StandardScaler(),LogisticRegression(C=s.C,max_iter=2000)).fit(d[s.c],d.y>=k) for k in(1,2,3)]; return s
    def predict(s,d): return sum(m.predict_proba(d[s.c])[:,1]for m in s.m)
class Mez:
    pass
class Mez:
    def fit(s,X,y): s.a=rid().fit(X,y); s.b=et().fit(X,y); return s
    def predict(s,X): return (s.a.predict(X)+s.b.predict(X))/2
class MO(M):
    def __init__(s,c): s.cols=c
    def fit(s,d):
        b=pd.qcut(d.t.rank(method='first'),5,labels=False).values; p=np.zeros(len(d))
        for k in range(5): p[b==k]=Ord(s.cols).fit(d[b!=k]).predict(d[b==k])
        s.c=cortes(p,d.y.values); s.m=Ord(s.cols).fit(d); return s
    def score(s,d): return s.m.predict(d)
MOD2={'calibrados por zona':lambda:Cal(True),'lineal S1':lambda:M(rid,S1),'lineal S2':lambda:M(rid,S2),'lineal S3':lambda:M(rid,S3),'ordinal S1':lambda:MO(S1),'ordinal S2':lambda:MO(S2),'ordinal S3':lambda:MO(S3),'mezcla cm':lambda:M(Mez,cm),'mezcla S3':lambda:M(Mez,S3)}
if __name__=='__main__':
    R=adelante(D,'2026-04-01','2026-10-01',MOD2)
    print(pd.DataFrame({k:med(v.y,v.p) for k,v in R.items()}).T.round(3).to_string())
