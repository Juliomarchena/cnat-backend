from dev2 import *
MOD3={'regla fija 1.15':Fija,'cortes calibrados':Cal,'calibrados por zona':lambda:Cal(True),'lineal S1':lambda:M(rid,S1),'lineal S3':lambda:M(rid,S3),'lineal cm':lambda:M(rid,cm),'ordinal S2':lambda:MO(S2),'ordinal S3':lambda:MO(S3),'extra cm':lambda:M(et,cm),'boost cm':lambda:M(gb,cm),'mezcla cm':lambda:M(Mez,cm)}
R=adelante(D,'2025-01-01','2026-07-01',MOD3,'2MS'); import pickle; pickle.dump(R,open('dev3.pkl','wb'))
print('DESARROLLO ene-2025 a jun-2026, siempre hacia adelante'); print(pd.DataFrame({k:med(v.y,v.p) for k,v in R.items()}).T.round(3).to_string())
