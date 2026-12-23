"""Pruebas del pronóstico de oleaje. Uso: python tests/test_olas_estimacion.py"""
import asyncio, copy, json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import olas_estimacion as oe
from olas_modelo import CELDAS, predecir, revisar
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
horas = {c0 + timedelta(hours=h): {p: (1.2, 14.0, 215.0) for p in CELDAS} for h in range(0, 151, 6)}
v = oe.armar(horas, M, c0, ahora)
ok("seis días de cuatro tramos", all(len(x) == 24 and None not in x for x in v["zonas"].values()) and v["desde"] == "2026-12-23")
try: oe.armar({k: x for k, x in horas.items() if k < c0 + timedelta(hours=60)}, M, c0, ahora); ok("pronóstico incompleto no se muestra", False)
except ValueError: ok("pronóstico incompleto no se muestra", True)
oe._ultima.update(v=v)
ok("vigente a las 14 h", oe.vigente(ahora) is v); ok("vencido a las 37 h", oe.vigente(c0 + timedelta(hours=37)) is None)
app = FastAPI(); app.include_router(oe.router); c = TestClient(app)
ok("sin pase no entra", c.post("/api/olas/modelo", json={}).status_code == 401)
ok("con pase falso no entra", c.post("/api/olas/modelo", json={}, headers={"Authorization": "Bearer a.b.c"}).status_code == 401)
class T:
    def __init__(s): s.f = []
    def table(s, n): return s
    def upsert(s, x, **k): s.f.append(x); return s
    def execute(s): return s
app.state.supabase = T(); app.dependency_overrides[oe.pase] = lambda: None
ok("modelo bueno se guarda", c.post("/api/olas/modelo", json={"modelo": M, "medidas": {}, "activo": True}).status_code == 200 and app.state.supabase.f[0]["activo"] is True)
m = copy.deepcopy(M); m["escala"] = 9
ok("modelo malo se rechaza", c.post("/api/olas/modelo", json={"modelo": m, "medidas": {}, "activo": True}).status_code == 422 and len(app.state.supabase.f) == 1)
sys.exit(mal)
