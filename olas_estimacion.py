"""
olas_estimacion.py — v1.0
CNAT · Estimación propia de oleaje anómalo a 5 días, por zona del litoral y tramo de 6 horas. MICROHELP © 2026

Pronóstico: GFS-Wave de la NOAA (0.25°, archivo público en Amazon S3, sin clave).
Modelo:     modelo_oleaje.json — regresión lineal entrenada con los avisos de la DHN de 2024 a 2026. Estima el nivel que
            la Marina pondría en su aviso; no mide olas ni reemplaza el aviso oficial.
Es una pieza aparte: si falla, el tablero sigue igual y la franja no se muestra. No toca la sirena ni Telegram.
"""

import json
import asyncio
import logging
import statistics
from pathlib import Path
from datetime import datetime, timedelta, timezone

import httpx

logger = logging.getLogger("cnat.estimacion")

URL    = "https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{d:%Y%m%d}/{d:%H}/wave/gridded/gfswave.t{d:%H}z.global.0p25.f{f:03d}.grib2"
MODELO = json.loads((Path(__file__).parent / "modelo_oleaje.json").read_text(encoding="utf-8"))
CELDAS = {p: tuple(c) for p, c in MODELO["celdas"].items()}
ZONAS  = MODELO["zonas"]
DIAS, PASO = 5, timedelta(hours=6)
_ultima = {"corrida": None, "v": None}


def celda(valores, ni, lat, lon):
    """Celda de mar más cercana (hasta 0.5°). La malla va de 90° N a 90° S y de 0° a 359.75°; la tierra viene en 9999."""
    j0, i0 = round((90 - lat) * 4), round((lon % 360) * 4)
    for d in range(3):
        c = [((j - j0) ** 2 + (i - i0) ** 2, float(valores[j * ni + i]))
             for j in range(j0 - d, j0 + d + 1) for i in range(i0 - d, i0 + d + 1) if valores[j * ni + i] < 9000]
        if c:
            return min(c)[1]
    return None


def leer_grib(b):
    import eccodes as ec             # solo aquí: si faltara la biblioteca, lo demás no se entera
    h = ec.codes_new_from_message(b)
    try:
        ec.codes_set(h, "missingValue", 9999)
        v, ni = ec.codes_get_values(h), ec.codes_get(h, "Ni")
        return {p: celda(v, ni, *c) for p, c in CELDAS.items()}
    finally:
        ec.codes_release(h)


async def leer_hora(c, corrida, f):
    """→ (hora válida, {puerto: (altura, período)}) o None si la NOAA aún no publicó ese archivo"""
    url = URL.format(d=corrida, f=f)
    r = await c.get(url + ".idx")
    if r.status_code in (403, 404):
        return None
    r.raise_for_status()
    ls  = [x.split(":") for x in r.text.strip().split("\n")]
    out = {}
    for k, x in enumerate(ls):
        if x[3] in ("HTSGW", "PERPW"):
            fin = int(ls[k + 1][1]) - 1 if k + 1 < len(ls) else ""
            b = await c.get(url, headers={"Range": f"bytes={x[1]}-{fin}"})
            b.raise_for_status()
            out[x[3]] = await asyncio.to_thread(leer_grib, b.content)
    return corrida + timedelta(hours=f), {p: (out["HTSGW"][p], out["PERPW"][p]) for p in CELDAS}


def estimar(horas):
    """{hora UTC: {puerto: (altura, período)}} → {zona: {hora UTC: nivel 0-3}}. Mismas cuentas que en el entrenamiento."""
    k, out = MODELO["coef"], {}
    for z, puertos in ZONAS.items():
        r, t = {}, {}
        for h, v in horas.items():
            mes = str((h - timedelta(hours=5)).month)
            a = [v[p][0] / MODELO["normal"][p][mes] for p in puertos if v.get(p) and v[p][0] is not None]
            b = [v[p][1] for p in puertos if v.get(p) and v[p][1] is not None]
            if len(a) == len(puertos) and b:
                r[h], t[h] = statistics.median(a), statistics.median(b)
        out[z] = {}
        for h in r:
            cerca = [r[h + n * PASO] for n in range(-4, 5) if h + n * PASO in r]
            if len(cerca) >= 5:
                s = MODELO["b"] + k["r"] * r[h] + k["r_max"] * max(cerca) + k["T"] * t[h] + k["z_" + z]
                out[z][h] = sum(s >= c for c in MODELO["cortes"])
    return out


def armar(niveles, corrida, ahora):
    """Días de Lima desde hoy, con 4 tramos por zona: lo que dibuja la pantalla."""
    hoy  = (ahora - timedelta(hours=5)).date()
    dias = [hoy + timedelta(days=i) for i in range(DIAS + 1)]
    hora = lambda d, i: datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc) + i * PASO      # 01, 07, 13 y 19 h de Lima
    zonas = {z: [niveles[z].get(hora(d, i)) for d in dias for i in range(4)] for z in ZONAS}
    if any(sum(x is None for x in v) > 4 for v in zonas.values()):
        raise ValueError("pronóstico incompleto")
    return {"corrida": corrida.isoformat(), "calculado": ahora.isoformat(), "modelo": MODELO["version"],
            "desde": dias[0].isoformat(), "zonas": zonas}


async def calcular(ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    base  = ahora.replace(hour=ahora.hour // 12 * 12, minute=0, second=0, microsecond=0)
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)"}) as c:
        for corrida in (base, base - timedelta(hours=12), base - timedelta(hours=24)):       # la más reciente que esté completa
            if _ultima["corrida"] == corrida and _ultima["v"]["desde"] == (ahora - timedelta(hours=5)).date().isoformat():
                return _ultima["v"]
            if (await c.head(URL.format(d=corrida, f=24 * (DIAS + 2)) + ".idx")).status_code == 200:
                break
        else:
            raise RuntimeError("la NOAA no tiene un pronóstico completo de las últimas 36 horas")
        # lo ya ocurrido (desde anteayer) sale de las corridas anteriores; lo que viene, de la última
        pedidos = [(corrida - timedelta(hours=12 * n), f) for n in (5, 4, 3, 2, 1) for f in (0, 6)] + [(corrida, f) for f in range(0, 24 * (DIAS + 2) + 1, 6)]
        horas, sem = {}, asyncio.Semaphore(4)

        async def uno(p):
            async with sem:
                return await leer_hora(c, *p)
        for x in await asyncio.gather(*(uno(p) for p in pedidos)):
            if x:
                horas[x[0]] = x[1]
    v = armar(estimar(horas), corrida, ahora)
    _ultima.update(corrida=corrida, v=v)
    return v


async def actualizar_estimacion(supabase):
    ini = datetime.now()
    try:
        antes = _ultima["v"]
        v = await calcular()
        if v is not antes:           # se guarda cada corrida para medir después cuánto acertó
            await asyncio.to_thread(lambda: supabase.table("wave_estimates").upsert(
                {"corrida": v["corrida"], "desde": v["desde"], "modelo": v["modelo"], "zonas": v["zonas"]}, on_conflict="corrida,desde,modelo").execute())
            logger.info(f"🌊 Estimación de oleaje: corrida {v['corrida'][:13]} en {(datetime.now() - ini).total_seconds():.0f} s")
    except Exception as e:
        logger.error(f"🌊 Estimación de oleaje: {e!r}")


def vigente(ahora=None):
    """La última estimación, o None si tiene más de 36 horas: una estimación vieja no se muestra."""
    v = _ultima["v"]
    if not v or (ahora or datetime.now(timezone.utc)) - datetime.fromisoformat(v["corrida"]) > timedelta(hours=36):
        return None
    return v
