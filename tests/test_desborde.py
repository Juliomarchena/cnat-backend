import json, os, sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import desborde as de
M = json.load(open(os.path.join(os.path.dirname(__file__), "..", "modelo_marea.json")))
malas = 0
def ok(n, c):
    global malas
    malas += not c
    print("PASS" if c else "FAIL", n)
def rechaza(f):
    x = json.loads(json.dumps(M)); f(x)
    try: de.revisar_marea(x); return False
    except ValueError: return True
de.revisar_marea(M)
A = datetime(2026, 12, 23, 17, tzinfo=timezone.utc)
niv = lambda sobre, ps: [[p, (A - timedelta(hours=h)).isoformat(), de.marea(M, p, A - timedelta(hours=h)) + sobre + M["puertos"][p]["comun"]] for p in ps for h in range(1, 72)]
s = de.sobre_marea(M, niv(0.2, ["call", "chan", "paita", "mata"]), A)
ok("un puerto sin mareógrafo toma lo común", abs(s["pisco"] - 0.2 - M["puertos"]["pisco"]["comun"]) < 0.002)
ok("con dos puertos no se calcula", de.sobre_marea(M, niv(0.2, ["call", "chan"]), A) is None)
ok("los datos viejos no cuentan", de.sobre_marea(M, niv(0.2, ["call", "chan", "paita"]), A + timedelta(days=5)) is None)
ini = datetime(2026, 12, 23, 5, tzinfo=timezone.utc)
olas = lambda k, g: {p: [(x["subida"] + k, g)] * 24 for p, x in M["puertos"].items()}
C, F = de.pronostico(M, s, olas(0, 1.0), ini), de.pronostico(M, s, olas(0.4, 1.8), ini)
c, f = C["dias"], F["dias"]
ok("144 horas y su máximo es el del día", all(len(F["horas"][p]) == 144 and max(F["horas"][p][24:48]) == f[p][1][0] for p in f))
ok("más ola, más índice", all(b[0] > a[0] for p in c for a, b in zip(c[p], f[p])))
ok("seis días y la hora dentro de su ventana", all(len(v) == 6 and all(a <= k <= b for _, _, k, a, b, _ in v) for v in f.values()))
ok("mar tranquilo y nivel normal: nada", all(x[1] == 0 for v in de.pronostico(M, {p: -0.2 for p in s}, olas(-0.2, 0.8), ini)["dias"].values() for x in v))
o = olas(0, 1.0); o["call"][5] = None
ok("un tramo sin olas deja ese día sin dato", de.pronostico(M, s, o, ini)["dias"]["call"][1] is None and de.pronostico(M, s, o, ini)["horas"]["call"][30] is None)
ok("rechaza marea absurda", rechaza(lambda m: m["puertos"]["call"].update(z0=90)) and rechaza(lambda m: m["puertos"]["call"]["ondas"].pop()))
ok("sin altura no rompe", de.subida({"SWELL1": None, "SWPER1": 12}) == 0)
def malo(l):
    try: de.revisar_limites(l); return False
    except ValueError: return True
ok("límites absurdos no entran", malo([0.1, 0.5]) and malo([0.5, 0.5]) and malo(["a", 1]) and malo(None) and de.revisar_limites([0.47, 0.54]) == (0.47, 0.54))
ok("con límites más altos hay menos avisos", sum(x[1] > 0 for v in de.pronostico(M, s, olas(0.1, 1.2), ini, (0.69, 0.8))["dias"].values() for x in v) < sum(x[1] > 0 for v in de.pronostico(M, s, olas(0.1, 1.2), ini, (0.3, 0.4))["dias"].values() for x in v))
sys.exit(malas > 0)
