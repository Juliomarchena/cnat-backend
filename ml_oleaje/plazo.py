from dev2 import *; import json
sys_p=json.load(open('gfs/gfs.json')); Zs={"norte":("tala2","paita","lobos","salav"),"centro":("chimb","chan","call","pisco","sjuan"),"sur":("mata","ilom2")}
r=[]
for d,f,p in sys_p:
    v=pd.Timestamp(d)+pd.Timedelta(hours=f); l=0 if f<=18 else (f-1)//24; t=(v-pd.Timedelta(hours=5)).floor('6h')
    for k,(H,T,_) in p.items():
        if H is not None: r.append((l,k,t,H,T))
q=pd.DataFrame(r,columns=['l','p','t','H','T']); print('filas',len(q),q.groupby('l').t.agg(['min','max','nunique']))
z0=q[(q.l==0)&(q.t>='2024-01-01')&(q.t<'2026-01-01')]; N=z0.groupby(['p',z0.t.dt.month]).H.mean(); q['r']=q.H/N.reindex(pd.MultiIndex.from_arrays([q.p,q.t.dt.month])).values
lab=D.set_index(['zona','t'])[['y','aviso']]; E={}
for l,g in q.groupby('l'):
    o=[]
    for z,ps in Zs.items():
        x=g[g.p.isin(ps)].groupby('t'); f=pd.DataFrame({'r':x.r.median(),'T':x['T'].median()}).sort_index(); f=f.reindex(pd.date_range(f.index.min(),f.index.max(),freq='6h'))
        f['r_max']=f.r.rolling(9,center=True,min_periods=5).max(); f['zona']=z
        for y in Zs: f['z_'+y]=int(y==z)
        o.append(f.rename_axis('t').reset_index().set_index(['zona','t']))
    E[l]=pd.concat(o).join(lab,how='inner').dropna(subset=['r']).reset_index().sort_values('t').reset_index(drop=True)
print('corr r con Copernicus',np.corrcoef(*E[0].merge(D[['zona','t','r']],on=['zona','t'])[['r_x','r_y']].values.T)[0,1].round(3))
def corre(ini,fin):
    F=pd.date_range(ini,fin,freq='MS'); R={}
    for a,b in zip(F[:-1],F[1:]):
        for l in E:
            te=E[l][(E[l].t>=a)&(E[l].t<b)]
            for n,src,f in(('regla simple',0,Fija),('modelo',0,lambda:M(rid,S1)),('modelo por plazo',l,lambda:M(rid,S1))):
                if n=='modelo por plazo' and (l==0 or a<pd.Timestamp('2025-10-01')): continue
                tr=E[src][E[src].t<a-pd.Timedelta(days=7)]
                R.setdefault((l,n),[]).append(te[['t','zona','y','aviso']].assign(p=f().fit(tr).predict(te)))
    return {k:pd.concat(v) for k,v in R.items()}
for ini,fin in(('2025-10-01','2026-07-01'),('2026-07-01','2027-01-01')):
    R=corre(ini,fin); T=pd.DataFrame({k:med(v.y,v.p) for k,v in R.items()}).T
    e={}
    for k,v in R.items(): g=v[v.aviso!=''].groupby(['aviso','zona'])[['y','p']].max(); e[k]=(int((g.y>=2).sum()),int(((g.y>=2)&(g.p>=2)).sum()),int(((g.y<2)&(g.p>=2)).sum()),int((g.y==3).sum()),int(((g.y==3)&(g.p>=2)).sum()))
    T['mod+/det/falsas/fuertes/fuertes_det']=pd.Series(e); print(ini,fin); print(T.sort_index().round(3).to_string())
