"""Pruebas del pronóstico de oleaje. Uso: python tests/test_olas_estimacion.py"""
import asyncio, copy, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import olas_estimacion as oe
from olas_modelo import CELDAS, predecir, revisar
from olas_costa import agitacion, rasgos, revisar_costa, trenes
from fastapi import FastAPI
from fastapi.testclient import TestClient

mal = 0
def ok(n, c):
    global mal
    mal += not c
    print("PASS" if c else "FAIL", n)

M = oe._modelo["m"]
def rechaza(f):
    m = copy.deepcopy(M); f(m)
    try: revisar(m); return False
    except (ValueError, KeyError, TypeError): return True
ok("el modelo incluido es válido", revisar(M) is M)
ok("rechaza coeficiente absurdo", rechaza(lambda m: m["w"].update(lnG=4.9)))
ok("rechaza no número", rechaza(lambda m: m["w"].update(T=float("nan"))))
ok("rechaza puerto de más", rechaza(lambda m: m["w"].update(x=1.0)))
ok("rechaza normales incompletas", rechaza(lambda m: m["normal"]["call"].pop("1")))
a, b = predecir(M, "call", 12, 1.0, 14, 215), predecir(M, "call", 12, 2.2, 14, 215)
ok("más ola en el pronóstico da más ola", b[0] > a[0] and b[1] > a[1] and b[2] >= b[1])
ahora = datetime(2026, 12, 23, 14, tzinfo=timezone.utc); c0 = datetime(2026, 12, 23, tzinfo=timezone.utc)
horas = {c0 + timedelta(hours=h): {p: {"HTSGW": 1.2, "PERPW": 14.0, "DIRPW": 215.0, "SWELL1": 1.0, "SWPER1": 13.0, "SWDIR1": 215.0} for p in CELDAS} for h in range(0, 151, 6)}
v = oe.armar(horas, M, c0, ahora)
ok("seis días de cuatro tramos", all(len(x) == 24 and None not in x for x in v["zonas"].values()) and v["desde"] == "2026-12-23")
ok("agitación en seis días por zona", all(len(x) == 24 and None not in x and x[0][1] in (0, 1, 2) for x in v["costa"].values()))
C = oe._modelo["costa"]
mar = lambda h: {p: {"SWELL1": 0.8, "SWPER1": 9, "SWDIR1": 200, **({"SWELL2": h, "SWPER2": 20, "SWDIR2": 308} if p == "paita" else {})} for p in CELDAS}
s0, s1 = rasgos([mar(0)] * 6), rasgos([mar(0)] * 2 + [mar(0.55)] + [mar(0)] * 5)
ef = {p: agitacion(C, p, s1[3][p]) / agitacion(C, p, s0[3][p]) for p in ("paita", "call", "salav")}
ok(f"la ola larga vista en Paita llega al Callao y casi no a Salaverry {({k: round(v, 1) for k, v in ef.items()})}", ef["call"] > 1.5 and ef["paita"] > 1.5 and ef["salav"] < ef["call"])
ok("24 horas después ya pasó", s1[6]["call"] == s0[3]["call"])
ok("tren sin período no rompe", trenes({"SWELL1": 1.0, "SWPER1": None, "SWDIR1": 200})[0] == 0)
def rechaza_c(f):
    m = copy.deepcopy(C); f(m)
    try: revisar_costa(m); return False
    except (ValueError, KeyError, TypeError): return True
ok("rechaza costa absurda", rechaza_c(lambda m: m["puertos"]["call"]["base"].__setitem__(1, -3)) and rechaza_c(lambda m: m.update(escala_base=9)) and rechaza_c(lambda m: m["puertos"].pop("mata")))
try: oe.armar({k: x for k, x in horas.items() if k < c0 + timedelta(hours=60)}, M, c0, ahora); ok("pronóstico incompleto no se muestra", False)
except ValueError: ok("pronóstico incompleto no se muestra", True)
oe._ultima.update(v=v)
ok("vigente a las 14 h", oe.vigente(ahora)["zonas"] is v["zonas"] and oe.vigente(ahora)["medido"] == []); ok("vencido a las 37 h", oe.vigente(c0 + timedelta(hours=37)) is None)
app = FastAPI(); app.include_router(oe.router); c = TestClient(app)
ok("sin pase no entra", c.post("/api/olas/modelo", json={}).status_code == 401)
ok("con pase falso no entra", c.post("/api/olas/modelo", json={}, headers={"Authorization": "Bearer a.b.c"}).status_code == 401)
class T:
    def __init__(s): s.f = []
    def table(s, n): return s
    def upsert(s, x, **k): s.f.append(x); return s
    def execute(s): return s
app.state.supabase = T(); app.dependency_overrides[oe.pase] = lambda: None
ok("modelo bueno se guarda", c.post("/api/olas/modelo", json={"modelo": M, "costa": C, "medidas": {}, "activo": True}).status_code == 200 and app.state.supabase.f[0]["activo"] is True)
m = copy.deepcopy(M); m["escala"] = 9
ok("modelo malo se rechaza", c.post("/api/olas/modelo", json={"modelo": m, "costa": C, "medidas": {}, "activo": True}).status_code == 422 and len(app.state.supabase.f) == 1)
ok("la agitación medida también pide pase", (app.dependency_overrides.clear() or c.get("/api/olas/costa?desde=2026-12-01").status_code) == 401)
sys.exit(mal)
