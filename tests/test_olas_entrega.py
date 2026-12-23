"""Entrega de MFWAM: pases falsos, contenido inválido y recorrido completo, con base en memoria (sin red ni Supabase).
   python tests/test_olas_entrega.py            → datos simulados
   OLAS_REALES=carpeta python tests/test_...    → serie.json y normal.json leídos de Copernicus"""
import os, sys, json, time, asyncio, base64, math, copy
from datetime import date, datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import httpx
from fastapi import FastAPI
from jose import jwt, jwk
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization as S
import olas_entrega as e, olas_comparacion as o
import main                                        # comprueba que el servidor carga con la ruta puesta
fallas = 0
def ck(n, x, d=""):
    global fallas; fallas += not x; print("PASS" if x else "FALLA", n, d)
assert "/api/olas/entrega" in str([getattr(r, "path", "") for r in main.app.routes]) or "/api/olas/entrega" in str(main.app.url_path_for("entregar"))

def par():
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return (k.private_bytes(S.Encoding.PEM, S.PrivateFormat.PKCS8, S.NoEncryption()).decode(),
            k.public_key().public_bytes(S.Encoding.PEM, S.PublicFormat.SubjectPublicKeyInfo).decode())
PRIV, PUB = par(); OTRA, _ = par()
JWK = {k: (v.decode() if isinstance(v, bytes) else v) for k, v in jwk.construct(PUB, "RS256").to_dict().items()} | {"kid": "k1", "kty": "RSA"}
pedidas = 0
class Red(httpx.AsyncBaseTransport):
    async def handle_async_request(s, r):
        global pedidas; pedidas += 1; assert str(r.url) == e.EMISOR + "/.well-known/jwks"
        return httpx.Response(200, json={"keys": [JWK]})
AC = httpx.AsyncClient
e.httpx = type("H", (), {"AsyncClient": lambda **k: AC(transport=Red()), "HTTPError": httpx.HTTPError})

def pase(clave=PRIV, kid="k1", alg="RS256", quita=(), **c):
    t = int(time.time()); d = {"iss": e.EMISOR, "aud": e.AUDIENCIA, "iat": t, "nbf": t, "exp": t + 300, "event_name": "schedule", **e.EXIGIDO, **c}
    return jwt.encode({k: v for k, v in d.items() if k not in quita}, clave, algorithm=alg, headers={"kid": kid})

class Q:
    def __init__(s, db, t): s.db, s.t, s.f, s.b, s.o, s.n = db, t, [], None, None, 10**9
    def select(s, *a): return s
    def eq(s, k, v): s.f.append((k, v)); return s
    def order(s, k, desc=False): s.o = k; return s
    def limit(s, n): s.n = n; return s
    def upsert(s, b, on_conflict, ignore_duplicates=False): s.b, s.k, s.i = json.loads(json.dumps(b, allow_nan=False)), on_conflict.split(","), ignore_duplicates; return s
    def execute(s):
        T = s.db.setdefault(s.t, {})
        if s.b is not None:
            for x in s.b:
                k = tuple(x[c] for c in s.k)
                if not (s.i and k in T): T[k] = x
            return type("R", (), {"data": s.b})
        r = [x for x in T.values() if all(x.get(k) == v for k, v in s.f)]
        if s.o: r.sort(key=lambda x: x[s.o], reverse=True)
        return type("R", (), {"data": r[:s.n]})
class DB:
    def __init__(s): s.d = {}
    def table(s, t): return Q(s.d, t)
app = FastAPI(); app.include_router(e.router); app.state.supabase = DB()
U = "http://prueba/api/olas/entrega"
async def pide(m, tok=None, cuerpo=None):
    async with AC(transport=httpx.ASGITransport(app=app)) as c:
        return await c.request(m, U, headers={"Authorization": f"Bearer {tok}"} if tok else {}, content=cuerpo)

FILA = {"zona": "sur", "dia": "2026-12-01", "razones": [1.1, None, 1.2, 0.9], "periodos": [14.0, None, 13, 12.5], "n_puertos": 2}
NORM = {"station_code": "call", "mes": 1, "normal_m": 1.5, "n": 744}
def cuerpo(fila={}, norm=None, **x): return json.dumps({"modelo": "mfwam_cmems", "dias": [{**FILA, **fila}], "normales": [{**NORM, **norm}] if norm is not None else [], **x})

async def corre():
    for n, tok, cod in [
        ("sin pase", None, 401), ("texto cualquiera", "abc.def.ghi", 401), ("firmado con otra llave", pase(OTRA), 401), ("llave desconocida", pase(OTRA, kid="zz"), 401),
        ("vencido", pase(iat=int(time.time()) - 900, nbf=int(time.time()) - 900, exp=int(time.time()) - 600), 401), ("sin vencimiento", pase(quita=("exp",)), 401),
        ("otro destinatario", pase(aud="https://github.com/Juliomarchena"), 401), ("sin destinatario", pase(quita=("aud",)), 401), ("otro emisor", pase(iss="https://otro.pe"), 401),
        ("firma simétrica HS256", pase("secreto", alg="HS256"), 401),
        ("otra rama", pase(ref="refs/heads/comparacion-oleaje"), 403), ("otro repositorio", pase(repository="otro/cnat-backend"), 403), ("mismo nombre, otro número", pase(repository_id="1"), 403),
        ("otro archivo de trabajo", pase(workflow_ref="Juliomarchena/cnat-backend/.github/workflows/x.yml@refs/heads/main"), 403), ("evento pull_request", pase(event_name="pull_request"), 403)]:
        r = [(await pide(m, tok, cuerpo() if m == "POST" else None)).status_code for m in ("GET", "POST")]
        ck("rechaza " + n, r == [cod, cod], r)
    sin = pase().split("."); h = base64.urlsafe_b64encode(b'{"alg":"none","kid":"k1"}').decode().rstrip("=")
    ck("rechaza alg none", (await pide("GET", f"{h}.{sin[1]}.")).status_code == 401)
    p = base64.urlsafe_b64encode(json.dumps({**json.loads(base64.urlsafe_b64decode(sin[1] + "==")), "x": 1}).encode()).decode().rstrip("=")
    ck("rechaza contenido alterado", (await pide("GET", f"{sin[0]}.{p}.{sin[2]}")).status_code == 401)
    ck("pide las llaves una sola vez", pedidas == 1, pedidas)
    man = (datetime.now(timezone.utc) + timedelta(days=2)).date().isoformat()
    for n, c in [("otro modelo", cuerpo(modelo="ww3")), ("otra zona", cuerpo({"zona": "este"})), ("fecha futura", cuerpo({"dia": man})), ("fecha antigua", cuerpo({"dia": "2020-01-01"})), ("razón NaN", cuerpo({"razones": [math.nan, 1, 1, 1]})),
                 ("razón infinita", cuerpo({"razones": [math.inf, 1, 1, 1]})), ("razón enorme", cuerpo({"razones": [99, 1, 1, 1]})), ("razón en texto", cuerpo({"razones": ["1", 1, 1, 1]})), ("tres razones", cuerpo({"razones": [1, 1, 1]})), ("sin razones", cuerpo({"razones": [None] * 4})),
                 ("período negativo", cuerpo({"periodos": [-1, 1, 1, 1]})), ("puertos de más", cuerpo({"n_puertos": 5})), ("campo extra", cuerpo({"origen": "x"})), ("puerto desconocido", cuerpo(norm={"station_code": "xx"})), ("mes 13", cuerpo(norm={"mes": 13})),
                 ("filas repetidas", cuerpo(dias=[FILA, FILA])), ("demasiadas filas", cuerpo(dias=[FILA] * 3001)), ("no es JSON", "hola")]:
        r = await pide("POST", pase(), c); ck("rechaza " + n, r.status_code == 422, r.status_code)
    ck("rechaza cuerpo de más de 1 MB", (await pide("POST", pase(), " " * 1_000_001)).status_code == 413)
    ck("nada se guardó", not any(app.state.supabase.d.values()))

    import olas_trabajo as t
    R = os.getenv("OLAS_REALES")
    if R: N, D = (json.load(open(f"{R}/{x}.json")) for x in ("normal", "serie"))
    def serie(a, b): return {(a + timedelta(hours=3 * i)).strftime("%Y-%m-%dT%H"): [1.5 + .3 * math.sin(i / 40), 14.0] for i in range(int((b - a).total_seconds() // 10800))}
    lecturas = []
    def leer(puntos, desde, hasta):
        lecturas.append((desde, hasta)); a, b = f"{desde}T00", f"{hasta}T24"
        if R: return {p: {h: v for h, v in (N if desde == "2023-01-01" else D)[p].items() if a <= h <= b} for p in puntos}
        return {p: serie(datetime.fromisoformat(desde), datetime.fromisoformat(hasta) + timedelta(days=1)) for p in puntos}
    t.leer, t.pase = leer, pase
    t.httpx = type("H", (), {"AsyncClient": lambda **k: AC(transport=httpx.ASGITransport(app=app)), "HTTPError": httpx.HTTPError})
    os.environ["BACKEND_URL"] = "http://prueba"
    await t.main(); d = app.state.supabase.d; z = d["wave_model_zone_day"]
    ck("primera entrega", len(d["wave_model_normal"]) == 132 and len(z) >= 1167 and len(lecturas) == 2, (len(d["wave_model_normal"]), len(z), lecturas))
    antes = copy.deepcopy(d["wave_model_normal"]); lecturas.clear(); await t.main()
    ck("segunda entrega: solo días recientes", len(lecturas) == 1 and d["wave_model_normal"] == antes, lecturas)
    if R:
        esp = {(f["zona"], f["dia"]): f for f in json.load(open(f"{R}/filas_cmems.json"))}
        dif = [k for k, f in esp.items() if (g := z.get(("mfwam_cmems", *k))) is None or any(abs((a or 0) - (b or 0)) > .0011 for a, b in zip(f["razones"], g["razones"])) or f["periodos"] != g["periodos"]]
        ck("iguales a filas_cmems.json", not [k for k in dif if k[1] < "2026-12-22"], dif)
    r = await pide("POST", pase(), cuerpo(norm={"normal_m": 9.0})); ck("lo normal no se reemplaza", r.status_code == 200 and d["wave_model_normal"] == antes)
asyncio.run(corre()); print("FALLAS:", fallas); sys.exit(bool(fallas))
