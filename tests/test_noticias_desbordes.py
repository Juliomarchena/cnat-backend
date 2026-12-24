import os, sys
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import noticias_desbordes as n
malas = 0
def ok(t, c):
    global malas
    malas += not c
    print("PASS" if c else "FAIL", t)
L = n.leer_titular
ok("inundó El Chaco es Pisco", L("Fuerte oleaje inunda playa El Chaco y bulevar de Paracas - Infobae") == ["pisco"])
ok("un aviso no es un desborde", L("Marina alerta por oleajes anómalos en el Callao hasta el 26 de diciembre") == [])
ok("lo que podría pasar no cuenta", L("Oleaje podría inundar calles de La Punta, Callao") == [] and L("Callao cierra plaza Grau ante el riesgo de inundaciones por oleajes") == [])
ok("otro país no cuenta", L("Fuerte oleaje inunda viviendas en Manabí, Ecuador") == [] and L("Olas gigantes inundan calles de California") == [])
ok("San Andrés isla no es Pisco", L("Oleaje inunda malecón de San Andrés, Colombia") == [])
t = datetime(2026, 12, 24, 2, tzinfo=timezone.utc)
N = lambda *m: [(t + timedelta(hours=i), "Oleaje inunda calles de Paracas", x, f"https://a/{i}") for i, x in enumerate(m)]
ok("un solo medio no basta, ni repetido, ni una red social", n.juntar(N("Infobae")) == [] and n.juntar(N("Infobae", "Infobae")) == [] and n.juntar(N("Infobae", "Facebook")) == [])
c = n.juntar(N("Infobae", "Andina"))
ok("dos medios sí, con la fecha de Lima", len(c) == 1 and c[0]["desde"] == date(2026, 12, 23) and c[0]["puerto"] == "pisco")
class T:                                                  # la tabla, en memoria
    def __init__(s, f): s.f, s.op = f, None
    def table(s, _): s.q = {}; s.op = "sel"; return s
    def select(s, _): return s
    def eq(s, k, v): s.q[k] = v; return s
    def lte(s, k, v): s.q["lte"] = (k, v); return s
    def gte(s, k, v): s.q["gte"] = (k, v); return s
    def insert(s, x): s.op = "ins"; s.x = x; return s
    def update(s, x): s.op = "upd"; s.x = x; return s
    def execute(s):
        class R: data = None
        if s.op == "ins": s.f.append({"id": len(s.f) + 1, "anulado": False, **s.x})
        elif s.op == "upd": next(f for f in s.f if f["id"] == s.q["id"]).update(s.x)
        else: R.data = [f for f in s.f if f["puerto"] == s.q["puerto"] and f[s.q["lte"][0]] <= s.q["lte"][1] and f[s.q["gte"][0]] >= s.q["gte"][1]]
        return R
f = []; b = T(f)
ok("se anota una vez", n.anotar(b, c) == 1 and n.anotar(b, c) == 0 and len(f) == 1 and len(f[0]["fuente"]) <= 500 and 3 <= len(f[0]["lugar"]) <= 120)
ok("si sigue al día siguiente, se alarga", n.anotar(b, [{**c[0], "desde": date(2026, 12, 24), "hasta": date(2026, 12, 25)}]) == 1 and len(f) == 1 and f[0]["hasta"] == "2026-12-25")
f[0]["anulado"] = True
ok("lo anulado no vuelve", n.anotar(b, c) == 0 and len(f) == 1)
sys.exit(malas > 0)
