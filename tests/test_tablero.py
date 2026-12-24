"""Recorre fetch_pacifico y /api/dashboard con una base simulada en memoria (sin red ni Supabase)."""
import os, sys, json, asyncio
from datetime import datetime, timedelta, timezone
D = os.path.join(os.path.dirname(__file__), "datos"); sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import httpx, main, fuentes_pacifico as f
AHORA = datetime.now(timezone.utc)
class Q:
    def __init__(s, db, t): s.db, s.t, s.f, s.l, s.o, s.act = db, t, [], None, None, None
    def __getattr__(s, n):
        def g(*a, **k):
            if n == "upsert": s.act = ("u", a[0])
            elif n == "insert": s.act = ("i", a[0])
            elif n == "update": s.act = ("p", a[0])
            elif n == "eq": s.f.append(lambda r: r.get(a[0]) == a[1])
            elif n == "in_": s.f.append(lambda r: r.get(a[0]) in a[1])
            elif n == "gte": s.f.append(lambda r: str(r.get(a[0]) or "") >= str(a[1]) if isinstance(a[1], str) else (r.get(a[0]) or 0) >= a[1])
            elif n == "lte": s.f.append(lambda r: str(r.get(a[0]) or "") <= str(a[1]))
            elif n == "limit": s.l = a[0]
            elif n == "order": s.o = (a[0], k.get("desc", False))
            return s
        return g
    def execute(s):
        T = s.db.setdefault(s.t, []); R = type("R", (), {})
        if s.act and s.act[0] in "ui":
            for x in s.act[1] if isinstance(s.act[1], list) else [s.act[1]]:
                T[:] = [r for r in T if "id" not in x or r.get("id") != x["id"]] + [dict(x)]
            R.data = s.act[1]
        else:
            r = [x for x in T if all(g(x) for g in s.f)]
            if s.act: [x.update(s.act[1]) for x in r]
            if s.o: r = sorted(r, key=lambda x: str(x.get(s.o[0]) or ""), reverse=s.o[1])
            R.data = [dict(x) for x in r[:s.l]]
        R.count = len(R.data); return R
class SB:
    def __init__(s): s.db = {}
    def table(s, t): return Q(s.db, t)
def ok(n, c, x=""): print("PASS" if c else "FAIL", n, x); assert c, n

async def run():
    sb = main.supabase = SB(); L = lambda n: open(os.path.join(D, n), encoding="utf-8").read()
    ids = "usgs emsc ptwc ndbc jma_sismo jma_tsunami bmkg ga inocar dimar igp dhn_avisos ww3_olas snam".split()
    sb.db["sources"] = [dict(id=i, status="inactive" if i == "snam" else "active", fetch_mode="realtime", fetch_interval_seconds=21600 if i == "ww3_olas" else 600, last_fetch=None) for i in ids]
    h = AHORA - timedelta(hours=3)
    sb.db["earthquakes"] = [main.build_earthquake_record("us1", "usgs", 7.1, 40, 44.0264, 147.6085, "75 km ENE of Shikotan, Russia", "2026-12-18T12:54:45+00:00")]
    q = json.loads(L("jma_quake.json")); jst = timezone(timedelta(hours=9)); T = h.astimezone(jst).isoformat(timespec="seconds")
    q.append({"eid": "n1", "at": T, "rdt": T, "ttl": "震源・震度情報", "en_anm": "Off the Coast of Iwate Prefecture", "cod": "+39.3+142.1-50000/", "mag": "7.6", "ift": "発表"})
    t = json.loads(L("jma_tsunami.json")); t.append({"ctt": "9", "eid": "n1", "rdt": T, "ift": "発表", "ser": 0, "cod": "+39.3+142.1-50000/", "mag": "7.6", "en_anm": "Off the Coast of Iwate Prefecture", "json": "x", "kind": [{"code": "210", "kind": "津波警報"}]})
    pag = {"quake/data": json.dumps(q), "tsunami/data": json.dumps(t), "bmkg": L("bmkg.json"), "ga.gov": L("ga.json"), "inocar": L("inocar.html"), "dimar": None}
    def resp(req):
        k = next(k for k in pag if k in str(req.url)); return httpx.Response(200, text=pag[k]) if pag[k] else httpx.Response(403)
    real = httpx.AsyncClient; httpx.AsyncClient = lambda **k: real(transport=httpx.MockTransport(resp), **{x: v for x, v in k.items() if x != "transport"})
    async def ciclo(): await f.fetch_pacifico(sb, main.log_fetch, main.build_earthquake_record, main.is_in_pacific)
    await ciclo(); n = len(sb.db["earthquakes"]), len(sb.db["tsunami_alerts"]); await ciclo()
    ok("volver a leer no duplica", n == (len(sb.db["earthquakes"]), len(sb.db["tsunami_alerts"])), n)
    S = {s["id"]: s for s in sb.db["sources"]}; ok("DIMAR falla y las demás siguen", S["dimar"]["status"] == "error" and S["inocar"]["status"] == "active" and S["inocar"]["last_fetch"])
    ok("Shikotan de JMA y GA no se guardó", not any(e["id"] in ("jma20261218215508", "ga2026yzhncs") for e in sb.db["earthquakes"]))
    await main.log_fetch("dhn_avisos", "success", 1); await main.log_fetch("ww3_olas", "success", 1); ok("letrero desde el registro", S["dhn_avisos"]["last_fetch"] or next(s for s in sb.db["sources"] if s["id"] == "dhn_avisos")["last_fetch"])
    d = await main.get_dashboard(user={}); k = d["kpis"]
    ok("antes de USGS: el sismo de Japón cuenta una vez", k["critical_count"] == 1, k["critical_count"])
    usgs = main.build_earthquake_record("us2", "usgs", 7.5, 45, 39.2, 142.3, "Japan", (h - timedelta(seconds=20)).isoformat()); sb.db["earthquakes"].append(usgs)
    d = await main.get_dashboard(user={}); k = d["kpis"]; e = [x["id"] for x in d["earthquakes"]]
    ok("llega USGS: sigue contando una vez y gana USGS", k["critical_count"] == 1 and "us2" in e and "jman1" not in e)
    ok("alertas activas: solo la alarma de Japón", k["active_alerts"] == 1 and d["alerts"][0]["source_id"] == "jma_tsunami" and d["alerts"][0]["vigente"], [(a["alert_type"], a["title"][:60]) for a in d["alerts"][:3]])
    ok("fuentes en línea reales", (k["sources_online"], k["total_sources"]) == (7, 13), (k["sources_online"], k["total_sources"]))
    json.dump({"earthquakes": d["earthquakes"], "alerts": d["alerts"], "kpis": k}, open(sys.argv[1], "w"), default=str) if len(sys.argv) > 1 else None
asyncio.run(run())
