from dev2 import *; import json
F={'regla actual (1.15)':Fija,'cortes calibrados':Cal,'aprendizaje automático':lambda:M(rid,S1)}
R=adelante(D,'2026-07-01','2027-01-01',F,'MS'); T=pd.DataFrame({k:med(v.y,v.p) for k,v in R.items()}).T; print(T.round(3).to_string())
b=R['regla actual (1.15)']; m=R['aprendizaje automático']; c=R['cortes calibrados']
sem=m.t.dt.to_period('W').astype(str).values; u=np.unique(sem); rg=np.random.default_rng(1); idx={s:np.where(sem==s)[0] for s in u}
def boot(a,b,n=1000):
    o=[]
    for _ in range(n):
        i=np.concatenate([idx[s] for s in rg.choice(u,len(u))]); x,y=med(m.y.values[i],a.p.values[i]),med(m.y.values[i],b.p.values[i]); o.append([x[k]-y[k] for k in('kappa','igual','detecta')])
    return np.percentile(o,[2.5,50,97.5],axis=0).round(3)
print('mejora vs regla kappa/igual/detecta\n',boot(m,b)); print('mejora vs cortes\n',boot(m,c))
print(pd.crosstab(m.y,m.p,rownames=['Marina'],colnames=['modelo']))
# episodios por aviso y zona: ¿marcó moderado o más en algún tramo cuando la Marina lo avisó?
X=D.loc[m.index,['aviso']].join(m)
for k,v in R.items():
    X['p']=v.p; g=X[X.aviso!=''].groupby(['aviso','zona']); e=g[['y','p']].max().ge(2).rename(columns={'y':'mar','p':'mod'})
    print(k,'episodios moderado+',int(e['mar'].sum()),'detectados',int((e['mar']&e['mod']).sum()),'| marcados sin que la Marina lo dijera',int((~e['mar']&e['mod']).sum()),'de',int((~e['mar']).sum()))
for z in('norte','centro','sur'): i=m.zona==z; print(z,{k:round(v,2) for k,v in med(m.y[i],m.p[i]).items()}, 'regla k',round(med(b.y[i],b.p[i])['kappa'],2))
f=M(rid,S1).fit(D); sc,rr=f.m[1],f.m[2]; print('coef',dict(zip(S1,(rr.coef_/sc.scale_).round(3))),'int',round(rr.intercept_-(rr.coef_*sc.mean_/sc.scale_).sum(),3),'cortes',np.round(f.c,3))
m.to_pickle('final_pred.pkl')
