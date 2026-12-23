import io,contextlib
with contextlib.redirect_stdout(io.StringIO()):
    from plazo import *
e=E[0]; te5=E[5]; F=pd.date_range('2025-10-01','2027-01-01',freq='MS'); rg=np.random.default_rng(0)
print('meses de entrenamiento | avisos | igual kappa detecta episodios(det/97) falsas | cop. con 5 días')
for modo in('recientes','azar'):
  for N_ in(3,6,9,12,18,99):
    rep=1 if modo=='recientes' or N_==99 else 6; ms=[]
    for s in range(rep):
        o=[];na=[]
        for a,b in zip(F[:-1],F[1:]):
            tr=e[e.t<a-pd.Timedelta(days=7)]
            if modo=='recientes': tr=tr[tr.t>=a-pd.DateOffset(months=N_)]
            else:
                M_=tr.t.dt.to_period('M'); u=M_.unique(); tr=tr[M_.isin(rg.choice(u,min(N_,len(u)),replace=False))]
            na.append(tr.aviso.nunique()); x=te5[(te5.t>=a)&(te5.t<b)]
            o.append(x[['y','aviso','zona']].assign(p=M(rid,S1).fit(tr).predict(x)))
        v=pd.concat(o); g=v[v.aviso!=''].groupby(['aviso','zona'])[['y','p']].max(); m=med(v.y,v.p)
        ms.append([np.mean(na),m['igual'],m['kappa'],m['detecta'],((g.y>=2)&(g.p>=2)).sum(),((g.y<2)&(g.p>=2)).sum(),((g.y==3)&(g.p==3)).sum()])
    print(modo,N_,np.round(np.mean(ms,0),3).tolist(),'±kappa',np.std([x[2] for x in ms]).round(3))
