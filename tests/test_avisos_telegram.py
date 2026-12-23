"""Avisos por Telegram con base y Telegram simulados (sin red ni Supabase)."""
import os, sys, io, json, asyncio, logging, functools
from datetime import datetime, timedelta, timezone
os.environ["OCEANWATCH_BOT_TOKEN"], os.environ["TELEGRAM_CODIGO"] = "123456:SECRETO-de_prueba", "mar-azul-2026"
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import httpx, avisos_telegram as at
salida = io.StringIO(); logging.basicConfig(level=logging.DEBUG, stream=salida)
A0 = datetime(2026, 12, 23, 15, 0, tzinfo=timezone.utc); iso = lambda m=0: (A0 + timedelta(minutes=m)).isoformat()
malas = 0
def ck(n, ok, x=""):
    global malas; malas += not ok; print("PASS" if ok else "FAIL", n, x)
T = lambda v: at._t(v) if isinstance(v, str) and v[:2] == "20" and "T" in v else v
PK = {"telegram_avisos": "clave", "telegram_suscriptores": "chat_id"}
class Q:
    def __init__(s, db, t): s.db, s.t, s.f, s.l, s.o, s.act = db, t, [], None, None, None
    def select(s, *_): return s
    def upsert(s, d, on_conflict=None, ignore_duplicates=False): s.act = ("u", d, ignore_duplicates); return s
    def update(s, d): s.act = ("p", d); return s
    def eq(s, c, v): s.f.append(lambda r: r.get(c) == v); return s
    def neq(s, c, v): s.f.append(lambda r: (json.dumps(r.get(c)) if isinstance(r.get(c), list) else r.get(c)) != v); return s
    def is_(s, c, v): s.f.append(lambda r: r.get(c) is None); return s
    def gte(s, c, v): s.f.append(lambda r: r.get(c) is not None and T(r[c]) >= T(v)); return s
    def gt(s, c, v): s.f.append(lambda r: r.get(c) is not None and T(r[c]) > T(v)); return s
    def lt(s, c, v): s.f.append(lambda r: r.get(c) is not None and T(r[c]) < T(v)); return s
    def order(s, c, desc=False): s.o = (c, desc); return s
    def limit(s, n): s.l = n; return s
    def execute(s):
        if s.db.roto == s.t: raise RuntimeError("tabla caída")
        filas, out = s.db.d.setdefault(s.t, []), []
        if s.act and s.act[0] == "u":
            k = PK[s.t]; ya = next((r for r in filas if r[k] == s.act[1][k]), None)
            if ya and not s.act[2]: ya.update(s.act[1]); out = [ya]
            elif not ya: n = {"creado": s.db.ahora.isoformat(), "pendientes": [], "datos": {}, **json.loads(json.dumps(s.act[1]))}; filas.append(n); out = [dict(n)]
        else:
            out = [r for r in filas if all(f(r) for f in s.f)]
            if s.act: [r.update(s.act[1]) for r in out]
            if s.o: out = sorted(out, key=lambda r: str(r.get(s.o[0])), reverse=s.o[1])
            out = [dict(r) for r in out[:s.l]]
        return type("R", (), {"data": out})
class DB:
    def __init__(s): s.d, s.roto, s.ahora = {}, None, A0
    def table(s, t): return Q(s, t)
class TG:
    """Servidor de Telegram de mentira."""
    def __init__(s): s.env, s.cola, s.n, s.modo = [], [], 0, "ok"
    def escribe(s, chat, txt, tipo="private"): s.n += 1; s.cola.append({"update_id": s.n, "message": {"text": txt, "chat": {"id": chat, "type": tipo, "first_name": "Julio"}}})
    def __call__(s, req):
        d = json.loads(req.content); met = req.url.path.rsplit("/", 1)[1]
        if s.modo == "caido": raise httpx.ConnectError("sin red " + str(req.url))
        if met == "getUpdates":
            s.cola = [u for u in s.cola if u["update_id"] >= d.get("offset", 0)]; return httpx.Response(200, json={"ok": True, "result": s.cola})
        if s.modo == "500": return httpx.Response(500, json={"description": "error"})
        if s.modo == "403": return httpx.Response(403, json={"description": "bloqueado"})
        s.env.append((d["chat_id"], d["text"])); return httpx.Response(200, json={"ok": True})
db, tg = DB(), TG()
at.httpx = type("H", (), {"AsyncClient": functools.partial(httpx.AsyncClient, transport=httpx.MockTransport(tg))})
class Reloj(datetime):
    @classmethod
    def now(cls, tz=None): return db.ahora
at.datetime = Reloj
def ciclo(m):
    db.ahora = A0 + timedelta(minutes=m); tg.env = []
    for l in ("usgs", "ptwc", "ioc_peru_tide"):
        if l not in caidas: db.d["fetch_log"] = [r for r in db.d.get("fetch_log", []) if r["source_id"] != l] + [{"source_id": l, "status": "success", "records_fetched": 5, "fetched_at": iso(m)}]
    db.d["sources"] = [{"id": "igp", "name": "IGP", "status": "active", "fetch_mode": "realtime", "fetch_interval_seconds": 300, "last_fetch": iso(m)}]
    asyncio.run(at.ciclo_telegram(db)); return [t for _, t in tg.env]
caidas = set()
eq = lambda i, src, mag, lat, lon, lugar, m: {"id": i, "source_id": src, "magnitude": mag, "depth_km": 30, "latitude": lat, "longitude": lon, "place": lugar, "event_time": iso(m)}
ptwc = lambda i, tipo, n, m, ev="26352050": {"id": i, "source_id": "ptwc", "alert_type": tipo, "title": "OFF COAST OF CENTRAL PERU", "issued_at": iso(m), "message": "", "raw_data": json.dumps({"title": "x", "links": [f"https://www.tsunami.gov/events/PHEB/2026/12/23/{ev}/{n}/WEPA40/WEPA40.txt"]})}
db.d.update(earthquakes=[eq("viejo", "usgs", 7.9, -12, -77, "Peru", -30)], tsunami_alerts=[ptwc("v0", "ALARMA", 1, -20, "1")], igp_tweets=[],
            dhn_avisos=[{"id": "oleaje-56-26", "tipo": "oleaje", "numero": "56-26", "valido_desde": "2026-12-22", "valido_hasta": "2026-12-26", "primera_lectura": iso(-600), "texto": ""}], sea_level_alerts=[])

# Vinculación
tg.escribe(7, "/start"); tg.escribe(8, "hola"); tg.escribe(9, "mar-azul-2026", "group")
r = ciclo(0); ck("desconocidos: solo pide el código; grupo: silencio", len(r) == 2 and all("privado" in x for x in r))
for _ in range(9): tg.escribe(8, "adivino")
r = ciclo(1); ck("intentos limitados", len(r) == 4, len(r))
tg.escribe(8, "mar-azul-2026"); ck("bloqueado ni con el código", ciclo(2) == [])
tg.escribe(7, "/start mar-azul-2026"); r = ciclo(3)
ck("vinculado, sin nada antiguo", len(r) == 1 and "Listo" in r[0]); ck("solo un suscriptor", len(db.d["telegram_suscriptores"]) == 1)

# Sismos
igp = {"id": "a1", "magnitude": 6.1, "depth_km": 40, "latitude": -12.68, "longitude": -77.14, "lugar": "47 km al O de Chilca, Cañete - Lima", "published_at": iso(9),
       "raw_text": "Fecha y Hora Local: 23/12/2026,10:05:15"}
db.d["earthquakes"] += [eq("bajo", "usgs", 5.4, -12, -77, "Peru", 5), eq("chile", "usgs", 6.5, -20, -70.5, "Iquique, Chile", 5), eq("indo", "bmkg", 7.8, -5, 130, "Molucas, Indonesia", 5)]
ck("5.4 Perú, 6.5 Chile e Indonesia sola: nada", ciclo(6) == [])
db.d["igp_tweets"].append(igp); r = ciclo(10); ck("IGP 6.1 avisa", len(r) == 1 and "EN EL PERÚ: M6.1" in r[0] and "10:05 a. m." in r[0]); print("-----\n" + (r[0] if r else "") + "\n-----")
db.d["earthquakes"].append(eq("us1", "usgs", 6.3, -12.7, -77.3, "51 km W of Chilca, Peru", 5)); ck("el mismo por USGS no se repite", ciclo(11) == [])
db.d["earthquakes"].append(eq("us2", "usgs", 7.1, -5.1, 130.2, "Banda Sea", 5)); r = ciclo(12); ck("Indonesia confirmada por USGS avisa", len(r) == 1 and "PACÍFICO" in r[0])
at._offset = None; at._fallos.clear(); ck("tras reiniciar no se repite nada", ciclo(13) == [])

# Tsunami
db.d["tsunami_alerts"].append(ptwc("p1", "ALERTA", 1, 14)); r = ciclo(15); ck("alerta de tsunami", len(r) == 1 and "ALERTA DE TSUNAMI VIGENTE" in r[0]); print("-----\n" + (r[0] if r else "") + "\n-----")
db.d["tsunami_alerts"].append(ptwc("p2", "ALERTA", 2, 16)); ck("otro boletín del mismo nivel: nada", ciclo(17) == [])
tg.escribe(7, "/silenciar 5"); r = ciclo(18); ck("silenciar", len(r) == 1 and "Sin avisos hasta" in r[0])
db.d["earthquakes"].append(eq("us3", "usgs", 7.6, 38, 142, "Honshu, Japan", 18)); db.d["tsunami_alerts"].append(ptwc("p3", "ALARMA", 3, 18))
r = ciclo(19); ck("en silencio solo pasa el tsunami, que subió a alarma", len(r) == 1 and "ALARMA DE TSUNAMI VIGENTE (antes: alerta)" in r[0])
db.d["tsunami_alerts"].append(ptwc("p4", "INFORMACION", 4, 20)); r = ciclo(21); ck("levantado una vez", len(r) == 1 and "LEVANTADO" in r[0]); ck("y no se repite", ciclo(22) == [])
tg.escribe(7, "/activar"); r = ciclo(23); ck("activar; lo silenciado no llega después", len(r) == 1 and "activados" in r[0])

# Marina y nivel del mar
db.d["dhn_avisos"].append({"id": "oleaje-57-26", "tipo": "oleaje", "numero": "57-26", "valido_desde": "2026-12-27", "valido_hasta": "2026-12-30", "primera_lectura": iso(23), "texto": "a) Litoral Norte (Zona de Tumbes hasta Salaverry): Oleaje moderado del noroeste. b) Litoral Centro (x): Oleaje ligero."})
mar = lambda i, n: {"id": i, "station_code": n[:4], "nombre": n, "inicio": iso(20), "creado": iso(23), "fin": None, "sobre_max_m": 0.46}
db.d["sea_level_alerts"] += [mar(1, "Chimbote"), mar(2, "Salaverry")]
r = ciclo(24); ck("oleaje y mar, un mensaje cada uno", len(r) == 2 and "57-26" in r[0] and "Litoral Norte" in r[0] and "Chimbote: 46 cm" in r[1] and "Salaverry" in r[1])
db.d["sea_level_alerts"].append(mar(3, "Callao")); r = ciclo(25); ck("puerto nuevo: solo ese", len(r) == 1 and "Callao" in r[0] and "Chimbote" not in r[0])

# Fallos
tg.modo = "500"; db.d["earthquakes"].append(eq("us4", "usgs", 7.5, -30, -178, "Kermadec Islands", 26)); ck("Telegram con error: no se cae", ciclo(27) == [])
tg.modo = "caido"; ciclo(28); tg.modo = "ok"; r = ciclo(31); ck("se entrega después", len(r) == 1 and "Kermadec" in r[0]); ck("y una sola vez", ciclo(32) == [])
db.roto = "tsunami_alerts"; db.d["earthquakes"].append(eq("us5", "usgs", 7.7, 50, 157, "Kuril Islands", 33)); ck("una tabla caída no frena lo demás", len(ciclo(34)) == 1)
db.roto = "telegram_avisos"; ck("sin tablas no se cae", ciclo(35) == []); db.roto = None

# Fuentes
caidas.add("usgs"); ck("menos de una hora: nada", ciclo(80) == []); r = ciclo(110); ck("más de una hora: avisa", len(r) == 1 and "FUENTE SIN DATOS" in r[0] and "USGS" in r[0]); ck("una vez", ciclo(111) == [])
caidas.clear(); r = ciclo(115); ck("recuperada", len(r) == 1 and "RECUPERADA" in r[0]); ck("una vez también", ciclo(116) == [])
tg.escribe(7, "/estado"); r = ciclo(117); ck("estado", len(r) == 1 and "vigentes: OFF" in r[0] and "M6.1" in r[0] and "1 de 1" in r[0]); print("-----\n" + (r[0] if r else "") + "\n-----")
tg.escribe(7, "/ayuda"); r = ciclo(118); ck("ayuda", len(r) == 1 and "/silenciar" in r[0])
tg.modo = "403"; db.d["earthquakes"].append(eq("us6", "usgs", 7.8, 52, 160, "Kamchatka", 119)); ciclo(120); ck("si cierra el bot queda inactivo", not db.d["telegram_suscriptores"][0]["activo"]); tg.modo = "ok"
at.TOKEN = ""; ck("sin token: apagado y sin tocar nada", not at.activo() and ciclo(121) == []); at.TOKEN = os.environ["OCEANWATCH_BOT_TOKEN"]
s = salida.getvalue(); ck("el token y el código no salen en los registros", "SECRETO" not in s and "mar-azul" not in s and "Telegram" in s, len(s))
print("FALLAS", malas); sys.exit(bool(malas))
