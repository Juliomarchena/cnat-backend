"""Prueba los lectores con respuestas reales guardadas el 23/12/2026.  python tests/test_fuentes_pacifico.py"""
import os, sys, json
from datetime import datetime, timedelta, timezone
D = os.path.join(os.path.dirname(__file__), "datos"); sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import fuentes_pacifico as f
AHORA = datetime(2026, 12, 23, 5, tzinfo=timezone.utc); S = AHORA - timedelta(days=7); B = AHORA - timedelta(days=30)
L = lambda n: open(os.path.join(D, n), encoding="utf-8").read()
pac = lambda a, o: -60 <= a <= 65 and (o <= -70 or o >= 100)
def ok(n, c, x=""):
    print("PASS" if c else "FAIL", n, x); assert c, n

j = f.parse_jma_sismos(json.loads(L("jma_quake.json")), S); [print("  ", x["event_time"], x["magnitude"], x["depth_km"], x["latitude"], x["longitude"], x["place"]) for x in j]
h = next(x for x in j if x["eq_id"] == "jma20261218215508")
ok("JMA usa el último informe y convierte grados y minutos", h["magnitude"] == 7.4 and abs(h["latitude"] - 43.688) < .01 and abs(h["longitude"] - 146.978) < .01 and h["depth_km"] == 52)
ok("JMA un registro por sismo", len({x["eq_id"] for x in j}) == len(j))
ok("JMA sin magnitud se ignora", not f.parse_jma_sismos([{"eid": "1", "rdt": "2026-12-22T00:00:00+09:00", "at": "2026-12-22T00:00:00+09:00", "cod": "+30.0+140.0-10000/", "mag": "Ｍ不明"}], S))
b = f.parse_bmkg(json.loads(L("bmkg.json")), S); [print("  ", x["event_time"], x["magnitude"], x["place"], x["tsunami_flag"]) for x in b]
ok("BMKG", len(b) == 3 and b[0]["place"].endswith("Indonesia") and not b[0]["tsunami_flag"])
g = f.parse_ga(json.loads(L("ga.json")), S, pac); [print("  ", x["event_time"], round(x["magnitude"], 1), x["place"]) for x in g]
ok("GA sin filas de prueba ni sismos del Atlántico", all("Greece" not in x["place"] and "Atlantic" not in x["place"] for x in g) and len(g) > 10)
t = f.parse_jma_tsunami(json.loads(L("jma_tsunami.json")), B); [print("  ", x["issued_at"], x["alert_type"], x["title"]) for x in t]
ok("JMA tsunami: cambios leves = informativo", len(t) == 2 and all(x["alert_type"] == "INFORMACION" for x in t))
ok("JMA niveles", [f.nivel_jma([k])[1] for k in ("大津波警報", "津波警報", "津波注意報", "津波注意報解除", "津波警報解除", "津波なし")] == ["ALARMA", "ALARMA", "ALERTA", "INFORMACION", "INFORMACION", "INFORMACION"] and f.nivel_jma(["津波警報"], "取消")[1] == "INFORMACION")
i = f.parse_inocar(L("inocar.html"), AHORA - timedelta(days=90)); [print("  ", x["issued_at"], x["alert_type"], x["title"]) for x in i]
ok("INOCAR no toma el M7.5 falso de Ica", not any("Ica" in x["title"] for x in i))
ok("INOCAR guarda el tsunami de Panamá", [x["alert_type"] for x in i if "Panama" in x["title"] and "7.7" in x["title"]] == ["INFORMACION", "ALERTA", "INFORMACION"])
d = f.parse_dimar(L("dimar.html"), AHORA - timedelta(days=90)); [print("  ", x["issued_at"], x["alert_type"], x["title"], x["raw_data"]) for x in d]
ok("DIMAR", [x["alert_type"] for x in d] == ["ALERTA", "INFORMACION"] and d[0]["issued_at"] == "2026-10-09T17:56:00+00:00")
for n, p in (("INOCAR", f.parse_inocar), ("DIMAR", f.parse_dimar)):
    try: p("<html>Access denied</html>", B); ok(n + " página ajena da error", False)
    except ValueError: ok(n + " página ajena da error", True)
E9 = datetime(2026, 10, 9, 21, tzinfo=timezone.utc)
v = f.marcar_vigentes([dict(x) for x in i + d], E9); ok("Alerta cancelada no queda vigente", not any(x["vigente"] for x in v))
v = f.marcar_vigentes([dict(x) for x in i + d if x["raw_data"]["n"] in (1, 4)], E9); ok("Alerta sin cancelar queda vigente", sum(x["vigente"] for x in v) == 2)
usgs = dict(id="us7000u727", source_id="usgs", magnitude=7.1, latitude=44.0264, longitude=147.6085, event_time="2026-12-18T12:54:45+00:00")
savu = dict(id="us7000u6yx", source_id="usgs", magnitude=5.9, latitude=-9.4871, longitude=121.3981, event_time="2026-12-18T07:06:48+00:00")
todos = [dict(x, id=x["eq_id"]) for x in j + b + g] + [usgs, savu]; u = f.sin_duplicados(todos)
ids = [x["id"] for x in u]; ok("Un solo registro por sismo, gana USGS", "us7000u727" in ids and "us7000u6yx" in ids and "jma20261218215508" not in ids and "ga2026yzhncs" not in ids and "bmkg20261218070649" not in ids, f"{len(todos)} → {len(u)}")
ok("Un sismo grande no se oculta tras uno pequeño", len(f.sin_duplicados([dict(usgs, magnitude=4.5), dict(h, id="x")])) == 2)
C = lambda c: f.clasificar_boletin_noaa("KURIL ISLANDS", f"<strong>Category:</strong> {c}<br />")[1]
ok("PTWC lee la categoría", [C(x) for x in ("Information", "Warning", "Watch", "Advisory", "Threat", "Cancellation")] == ["INFORMACION", "ALARMA", "ALERTA", "ALERTA", "ALERTA", "INFORMACION"])
s = lambda i, m, mode="realtime", st="active": f.fuente_en_linea({"status": st, "fetch_mode": mode, "fetch_interval_seconds": i, "last_fetch": (AHORA - timedelta(minutes=m)).isoformat()}, AHORA)
ok("En línea según el ritmo", s(300, 10) and not s(300, 20) and s(21600, 600) and not s(21600, 1000) and s(1800, 60) and not s(300, 1, "pending") and not s(300, 1, st="error"))
import time; big = [dict(usgs, id=str(k), event_time=(AHORA - timedelta(minutes=7 * k)).isoformat()) for k in range(900)]; t0 = time.time(); f.sin_duplicados(big); ok("rápido", time.time() - t0 < .3, f"{time.time() - t0:.3f}s")
