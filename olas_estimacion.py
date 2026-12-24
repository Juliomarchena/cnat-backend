"""
olas_estimacion.py — v2.3
CNAT · Pronóstico de oleaje de OceanWatch, hoy y 5 días, por zona del litoral y tramo de 6 horas. MICROHELP © 2026

Lee GFS-Wave de la NOAA (0.25°, archivo público en Amazon S3, sin clave), corrige la altura con olas_modelo.py y estima la
agitación en la costa por la ola larga con olas_costa.py. Con la marea (desborde.py) dice a qué hora podría salirse el mar.
El modelo se reentrena cada semana en GitHub Actions y llega por /api/olas/modelo; si no hay uno en la base, usa modelo_oleaje.json.
Es una pieza aparte: si falla, el tablero sigue igual y la franja no se muestra. No toca la sirena ni Telegram.
"""

import json
import asyncio
import logging
import statistics
from pathlib import Path
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from desborde import LIMITES as LIM_DESBORDE, pronostico, revisar_limites, revisar_marea, sobre_marea, subida
from olas_costa import LIMITES as LIM_COSTA, PUERTOS as PUERTOS_COSTA, TRENES, agitacion, rasgos, revisar_costa
from olas_modelo import CELDAS, ZONAS, nivel, predecir, revisar
from pase_github import solo_github

logger = logging.getLogger("cnat.estimacion")
router = APIRouter()

URL    = "https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{d:%Y%m%d}/{d:%H}/wave/gridded/gfswave.t{d:%H}z.global.0p25.f{f:03d}.grib2"
DIAS, PASO = 5, timedelta(hours=6)
CAMPOS = ("HTSGW", "PERPW", "DIRPW")
OTROS  = tuple(c for t in TRENES for c in t)          # trenes de olas: SWELL1, SWPER1, SWDIR1, …
leer_json = lambda n: json.loads((Path(__file__).parent / n).read_text(encoding="utf-8"))
_modelo = {"m": revisar(leer_json("modelo_oleaje.json")), "costa": revisar_costa(leer_json("modelo_costa.json")), "medidas": None, "limites": LIM_DESBORDE}
_ultima = {"clave": None, "v": None}
_medido = {"t": None, "v": []}
_marea  = revisar_marea(leer_json("modelo_marea.json"))
_salida = {"t": None, "v": None, "desde": None}


# ─── Lectura de la NOAA ───

def celda(valores, ni, lat, lon):
    """Posición de la celda de mar más cercana (hasta 0.5°). La malla va de 90° N a 90° S y de 0° a 359.75°; la tierra viene en 9999."""
    j0, i0 = round((90 - lat) * 4), round((lon % 360) * 4)
    for d in range(3):
        c = [((j - j0) ** 2 + (i - i0) ** 2, j * ni + i) for j in range(j0 - d, j0 + d + 1) for i in range(i0 - d, i0 + d + 1) if valores[j * ni + i] < 9000]
        if c:
            return min(c)[1]
    return None


def leer_grib(b, posiciones=None):
    """→ (valores por puerto, posiciones). Con posiciones dadas lee esas mismas celdas: un tren que no existe ahí queda en None."""
    import eccodes as ec             # solo aquí: si faltara la biblioteca, lo demás no se entera
    h = ec.codes_new_from_message(b)
    try:
        ec.codes_set(h, "missingValue", 9999)
        v, ni = ec.codes_get_values(h), ec.codes_get(h, "Ni")
        pos = posiciones or {p: celda(v, ni, *c) for p, c in CELDAS.items()}
        return {p: float(v[k]) if k is not None and v[k] < 9000 else None for p, k in pos.items()}, pos
    finally:
        ec.codes_release(h)


async def leer_hora(c, corrida, f, trenes=True):
    """→ (hora válida, {puerto: {campo: valor}}) o None si la NOAA no tiene ese archivo"""
    url = URL.format(d=corrida, f=f)
    r = await c.get(url + ".idx")
    if r.status_code in (403, 404):
        return None
    r.raise_for_status()
    ls  = [x.split(":") for x in r.text.strip().split("\n")]
    # «SWELL … 2 in sequence» → SWELL2
    con = {x[3] + (x[4][0] if "in sequence" in x[4] else ""): k for k, x in enumerate(ls)}
    if not all(n in con for n in CAMPOS):
        raise ValueError(f"faltan campos en {url}")
    out, pos = {p: {} for p in CELDAS}, None
    for n in CAMPOS + (OTROS if trenes else ()):
        if n not in con:
            continue
        k   = con[n]
        fin = int(ls[k + 1][1]) - 1 if k + 1 < len(ls) else ""
        b   = await c.get(url, headers={"Range": f"bytes={ls[k][1]}-{fin}"})
        b.raise_for_status()
        v, q = await asyncio.to_thread(leer_grib, b.content, pos if n in OTROS else None)
        pos = pos or q               # la celda de cada puerto la fija la altura total
        for p in CELDAS:
            out[p][n] = v[p]
    return corrida + timedelta(hours=f), out


# ─── Pronóstico ───

def armar(horas, m, corrida, ahora):
    """Días de Lima desde hoy, con 4 tramos: altura (m), veces lo normal, nivel y nivel al que podría llegar por momentos."""
    hoy  = (ahora - timedelta(hours=5)).date()
    hora = lambda i: datetime(hoy.year, hoy.month, hoy.day, 6, tzinfo=timezone.utc) + i * PASO      # 01, 07, 13 y 19 h de Lima
    zonas, costa = {}, {}
    larga = rasgos([horas.get(hora(i)) for i in range(-3, 4 * (DIAS + 1))])       # tres tramos antes: la ola del norte tarda en bajar
    for z, puertos in ZONAS.items():
        fila = []
        for i in range(4 * (DIAS + 1)):
            v = horas.get(hora(i), {})
            x = {p: [v[p].get(c) for c in CAMPOS] for p in puertos if v.get(p)}
            r = [predecir(m, p, (hora(i) - timedelta(hours=5)).month, *q) for p, q in x.items() if None not in q and q[0] > 0]
            if len(r) < len(puertos):
                fila.append(None)
                continue
            alt, cen, top = (statistics.median(x) for x in zip(*r))
            fila.append([round(alt, 1), round(cen, 2), nivel(cen), max(nivel(cen), nivel(top))])
        if sum(x is None for x in fila) > 4:
            raise ValueError("pronóstico incompleto")
        zonas[z] = fila
        costa[z] = []                # el puerto que más se agitará en cada tramo
        for i in range(4 * (DIAS + 1)):
            a = [(round(agitacion(_modelo["costa"], p, larga[i + 3][p]), 1), p) for p in puertos if p in PUERTOS_COSTA and larga[i + 3].get(p) and larga[i + 3][p][0]]
            a = max(a) if a else None
            costa[z].append(a and [a[0], sum(a[0] >= x for x in LIM_COSTA), a[1]])
    # por puerto y tramo: cuánto sube la ola en la playa y cuánto se agita el agua. Lo usa «¿podría salirse el mar?»
    par   = lambda p, i: (subida(horas[hora(i)][p]), agitacion(_modelo["costa"], p, larga[i + 3][p])) if larga[i + 3].get(p) and larga[i + 3][p][0] else None
    orilla = {p: [par(p, i) for i in range(4 * (DIAS + 1))] for p in _marea["puertos"]}
    return {"corrida": corrida.isoformat(), "calculado": ahora.isoformat(), "desde": hoy.isoformat(),
            "modelo": m["version"], "hasta": m["hasta"], "pares": m["pares"], "medidas": _modelo["medidas"], "zonas": zonas, "costa": costa, "orilla": orilla}


async def calcular(ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    m     = _modelo["m"]
    base  = ahora.replace(hour=ahora.hour // 12 * 12, minute=0, second=0, microsecond=0)
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)"}) as c:
        for corrida in (base - timedelta(hours=12 * n) for n in range(3)):       # la más reciente que esté completa
            clave = (corrida, m["version"], _modelo["costa"]["version"], (ahora - timedelta(hours=5)).date())
            if _ultima["clave"] == clave:
                return _ultima["v"]
            if (await c.head(URL.format(d=corrida, f=24 * (DIAS + 1) + 6) + ".idx")).status_code == 200:
                break
        else:
            raise RuntimeError("la NOAA no tiene un pronóstico completo de las últimas 36 horas")
        # la madrugada de hoy puede ser anterior a la corrida: se toma de las dos de antes
        pedidos = [(corrida - timedelta(hours=h), f) for h in (36, 24, 12) for f in (0, 6)] + [(corrida, f) for f in range(0, 24 * (DIAS + 1) + 7, 6)]
        sem = asyncio.Semaphore(4)

        async def uno(p):
            async with sem:
                return await leer_hora(c, *p)
        horas = dict(x for x in await asyncio.gather(*(uno(p) for p in pedidos)) if x)
    v = armar(horas, m, corrida, ahora)
    _ultima.update(clave=clave, v=v)
    return v


async def cargar_modelo(supabase):
    """El último modelo aprobado en la base; si no hay o viene mal, se queda el que ya estaba."""
    f = (await asyncio.to_thread(lambda: supabase.table("wave_models").select("modelo,costa,medidas,limites").eq("activo", True)
                                 .order("creado", desc=True).limit(1).execute())).data
    if f:
        _modelo.update(m=revisar(f[0]["modelo"]), medidas=f[0]["medidas"])
        if f[0].get("costa"):
            _modelo["costa"] = revisar_costa(f[0]["costa"])
        if f[0].get("limites"):
            _modelo["limites"] = revisar_limites(f[0]["limites"])


async def actualizar_estimacion(supabase):
    ini = datetime.now()
    try:
        await cargar_modelo(supabase)
    except Exception as e:
        logger.error(f"🌊 Modelo de oleaje: {e!r}")
    try:
        antes = _ultima["v"]
        v = await calcular()
        if v is not antes:           # se guarda cada corrida para poder medir después cuánto acertó
            await asyncio.to_thread(lambda: supabase.table("wave_estimates").upsert(
                {k: v[k] for k in ("corrida", "desde", "modelo", "zonas", "costa")}, on_conflict="corrida,desde,modelo").execute())
            logger.info(f"🌊 Pronóstico de oleaje: corrida {v['corrida'][:13]}, modelo {v['modelo']}, en {(datetime.now() - ini).total_seconds():.0f} s")
    except Exception as e:
        logger.error(f"🌊 Pronóstico de oleaje: {e!r}")
    await actualizar_salida(supabase)      # enseguida, con las olas recién calculadas; después sigue cada 15 minutos


async def medir_ahora(supabase):
    """Agitación que miden los mareógrafos en las últimas 3 horas, en veces lo habitual de cada puerto"""
    r = (await asyncio.to_thread(lambda: supabase.rpc("agitacion_ahora", {}).execute())).data or []
    hab = _modelo["costa"]["puertos"]
    _medido.update(t=datetime.now(timezone.utc), v=sorted(([p, round(cm / hab[p]["habitual_cm"], 1), h] for p, cm, h in r if p in hab), key=lambda x: -x[1]))


async def actualizar_medida(supabase):
    try:
        await medir_ahora(supabase)
    except Exception as e:
        logger.error(f"🌊 Agitación medida: {e!r}")


async def mirar_salida(supabase, ahora=None):
    """¿A qué hora podría salirse el mar? Con el último pronóstico de olas y el nivel que miden hoy los mareógrafos."""
    v, ahora = _ultima["v"], ahora or datetime.now(timezone.utc)
    if not v:
        return
    n = (await asyncio.to_thread(lambda: supabase.rpc("nivel_3_dias", {}).execute())).data or []
    s = sobre_marea(_marea, n, ahora)
    if not s:                        # sin mareógrafos suficientes no se calcula; el anterior vence solo
        return
    d = pronostico(_marea, s, v["orilla"], datetime.fromisoformat(v["desde"]).replace(tzinfo=timezone.utc) + timedelta(hours=5), _modelo["limites"])
    nuevo = _salida.get("clave") != (v["corrida"], v["desde"])
    _salida.update(t=ahora, v=d, desde=v["desde"], clave=(v["corrida"], v["desde"]))
    if nuevo:                        # uno por corrida, para medir después cuánto acertó
        await asyncio.to_thread(lambda: supabase.table("wave_estimates").update({"desborde": d}).eq("corrida", v["corrida"])
                                .eq("desde", v["desde"]).eq("modelo", v["modelo"]).execute())


async def actualizar_salida(supabase):
    try:
        await mirar_salida(supabase)
    except Exception as e:
        logger.error(f"🌊 ¿Podría salirse el mar?: {e!r}")


def vigente(ahora=None):
    """El último pronóstico, o None si tiene más de 36 horas: uno viejo no se muestra."""
    v = _ultima["v"]
    if not v or (ahora or datetime.now(timezone.utc)) - datetime.fromisoformat(v["corrida"]) > timedelta(hours=36):
        return None
    fresco = _medido["t"] and (ahora or datetime.now(timezone.utc)) - _medido["t"] < timedelta(hours=1)
    salida = _salida["t"] and _salida["desde"] == v["desde"] and (ahora or datetime.now(timezone.utc)) - _salida["t"] < timedelta(hours=3)
    return {**{k: x for k, x in v.items() if k != "orilla"}, "medido": _medido["v"] if fresco else [], "desborde": _salida["v"] if salida else None}


# ─── Entrega semanal desde GitHub Actions ───

pase = solo_github("cnat-backend-modelo", "olas_reentreno.yml")


@router.post("/api/olas/modelo", dependencies=[Depends(pase)], include_in_schema=False)
async def recibir_modelo(request: Request):
    crudo = b""
    async for parte in request.stream():
        crudo += parte
        if len(crudo) > 50_000:
            raise HTTPException(413, "Demasiado grande")
    try:
        d = json.loads(crudo)
        m, costa, medidas, activo = revisar(d["modelo"]), revisar_costa(d["costa"]), dict(d["medidas"]), d["activo"] is True
        limites = revisar_limites(d["limites"]) if d.get("limites") else None
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(422, f"Modelo no válido: {e}")
    await asyncio.to_thread(lambda: request.app.state.supabase.table("wave_models").upsert(
        {"version": m["version"], "modelo": m, "costa": costa, "medidas": medidas, "activo": activo, **({"limites": list(limites)} if limites else {})}, on_conflict="version").execute())
    logger.info(f"🌊 Modelo de oleaje {m['version']} recibido: {'en uso' if activo else 'guardado, no reemplaza al vigente'}")
    return {"version": m["version"], "activo": activo}


@router.get("/api/olas/costa", dependencies=[Depends(pase)], include_in_schema=False)
async def agitacion_medida(request: Request, desde: date):
    """Agitación medida por los mareógrafos, para el reentrenamiento: [puerto, tramo de Lima, cm, horas]"""
    if desde < (datetime.now(timezone.utc) - timedelta(days=90)).date():
        raise HTTPException(422, "Como mucho 90 días")
    r = await asyncio.to_thread(lambda: request.app.state.supabase.rpc("agitacion_costa", {"p_desde": desde.isoformat()}).execute())
    return r.data or []


@router.get("/api/olas/desbordes", dependencies=[Depends(pase)], include_in_schema=False)
async def desbordes_reales(request: Request, desde: date):
    """Para que los límites aprendan: los desbordes registrados y lo que se pronosticó tres días antes de cada fecha"""
    if desde < (datetime.now(timezone.utc) - timedelta(days=90)).date():
        raise HTTPException(422, "Como mucho 90 días")
    sb = request.app.state.supabase
    reg, est = await asyncio.gather(
        asyncio.to_thread(lambda: sb.table("desbordes").select("puerto,desde,hasta").eq("anulado", False).execute()),
        asyncio.to_thread(lambda: sb.table("wave_estimates").select("desde,dias:desborde->dias").gte("desde", desde.isoformat()).not_.is_("desborde", "null").order("corrida").execute()))
    pro = {}
    for e in est.data or []:
        dia = (date.fromisoformat(e["desde"]) + timedelta(days=3)).isoformat()
        pro.update({(p, dia): d[3][0] for p, d in (e["dias"] or {}).items() if len(d) > 3 and d[3]})
    return {"registro": [[r["puerto"], r["desde"], r["hasta"]] for r in reg.data or []], "pronosticos": [[p, d, v] for (p, d), v in pro.items()]}
