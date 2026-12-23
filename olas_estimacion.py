"""
olas_estimacion.py — v2.0
CNAT · Pronóstico de oleaje de OceanWatch, hoy y 5 días, por zona del litoral y tramo de 6 horas. MICROHELP © 2026

Lee GFS-Wave de la NOAA (0.25°, archivo público en Amazon S3, sin clave) y lo corrige con olas_modelo.py.
El modelo se reentrena cada semana en GitHub Actions y llega por /api/olas/modelo; si no hay uno en la base, usa modelo_oleaje.json.
Es una pieza aparte: si falla, el tablero sigue igual y la franja no se muestra. No toca la sirena ni Telegram.
"""

import json
import asyncio
import logging
import statistics
from pathlib import Path
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request

from olas_modelo import CELDAS, ZONAS, nivel, predecir, revisar
from pase_github import solo_github

logger = logging.getLogger("cnat.estimacion")
router = APIRouter()

URL    = "https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{d:%Y%m%d}/{d:%H}/wave/gridded/gfswave.t{d:%H}z.global.0p25.f{f:03d}.grib2"
DIAS, PASO = 5, timedelta(hours=6)
CAMPOS = ("HTSGW", "PERPW", "DIRPW")
_modelo = {"m": revisar(json.loads((Path(__file__).parent / "modelo_oleaje.json").read_text(encoding="utf-8"))), "medidas": None}
_ultima = {"clave": None, "v": None}


# ─── Lectura de la NOAA ───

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
    """→ (hora válida, {puerto: (altura, período, dirección)}) o None si la NOAA no tiene ese archivo"""
    url = URL.format(d=corrida, f=f)
    r = await c.get(url + ".idx")
    if r.status_code in (403, 404):
        return None
    r.raise_for_status()
    ls  = [x.split(":") for x in r.text.strip().split("\n")]
    out = {}
    for k, x in enumerate(ls):
        if x[3] in CAMPOS:
            fin = int(ls[k + 1][1]) - 1 if k + 1 < len(ls) else ""
            b = await c.get(url, headers={"Range": f"bytes={x[1]}-{fin}"})
            b.raise_for_status()
            out[x[3]] = await asyncio.to_thread(leer_grib, b.content)
    return corrida + timedelta(hours=f), {p: tuple(out[k][p] for k in CAMPOS) for p in CELDAS}


# ─── Pronóstico ───

def armar(horas, m, corrida, ahora):
    """Días de Lima desde hoy, con 4 tramos: altura (m), veces lo normal, nivel y nivel al que podría llegar por momentos."""
    hoy  = (ahora - timedelta(hours=5)).date()
    hora = lambda i: datetime(hoy.year, hoy.month, hoy.day, 6, tzinfo=timezone.utc) + i * PASO      # 01, 07, 13 y 19 h de Lima
    zonas = {}
    for z, puertos in ZONAS.items():
        fila = []
        for i in range(4 * (DIAS + 1)):
            v = horas.get(hora(i), {})
            r = [predecir(m, p, (hora(i) - timedelta(hours=5)).month, *v[p]) for p in puertos if v.get(p) and None not in v[p] and v[p][0] > 0]
            if len(r) < len(puertos):
                fila.append(None)
                continue
            alt, cen, top = (statistics.median(x) for x in zip(*r))
            fila.append([round(alt, 1), round(cen, 2), nivel(cen), max(nivel(cen), nivel(top))])
        if sum(x is None for x in fila) > 4:
            raise ValueError("pronóstico incompleto")
        zonas[z] = fila
    return {"corrida": corrida.isoformat(), "calculado": ahora.isoformat(), "desde": hoy.isoformat(),
            "modelo": m["version"], "hasta": m["hasta"], "pares": m["pares"], "medidas": _modelo["medidas"], "zonas": zonas}


async def calcular(ahora=None):
    ahora = ahora or datetime.now(timezone.utc)
    m     = _modelo["m"]
    base  = ahora.replace(hour=ahora.hour // 12 * 12, minute=0, second=0, microsecond=0)
    async with httpx.AsyncClient(timeout=60, headers={"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)"}) as c:
        for corrida in (base - timedelta(hours=12 * n) for n in range(3)):       # la más reciente que esté completa
            clave = (corrida, m["version"], (ahora - timedelta(hours=5)).date())
            if _ultima["clave"] == clave:
                return _ultima["v"]
            if (await c.head(URL.format(d=corrida, f=24 * (DIAS + 1) + 6) + ".idx")).status_code == 200:
                break
        else:
            raise RuntimeError("la NOAA no tiene un pronóstico completo de las últimas 36 horas")
        # la madrugada de hoy puede ser anterior a la corrida: se toma de las dos de antes
        pedidos = [(corrida - timedelta(hours=h), f) for h in (24, 12) for f in (0, 6)] + [(corrida, f) for f in range(0, 24 * (DIAS + 1) + 7, 6)]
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
    f = (await asyncio.to_thread(lambda: supabase.table("wave_models").select("modelo,medidas").eq("activo", True)
                                 .order("creado", desc=True).limit(1).execute())).data
    if f:
        _modelo.update(m=revisar(f[0]["modelo"]), medidas=f[0]["medidas"])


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
                {k: v[k] for k in ("corrida", "desde", "modelo", "zonas")}, on_conflict="corrida,desde,modelo").execute())
            logger.info(f"🌊 Pronóstico de oleaje: corrida {v['corrida'][:13]}, modelo {v['modelo']}, en {(datetime.now() - ini).total_seconds():.0f} s")
    except Exception as e:
        logger.error(f"🌊 Pronóstico de oleaje: {e!r}")


def vigente(ahora=None):
    """El último pronóstico, o None si tiene más de 36 horas: uno viejo no se muestra."""
    v = _ultima["v"]
    if not v or (ahora or datetime.now(timezone.utc)) - datetime.fromisoformat(v["corrida"]) > timedelta(hours=36):
        return None
    return v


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
        m, medidas, activo = revisar(d["modelo"]), dict(d["medidas"]), d["activo"] is True
    except (ValueError, KeyError, TypeError) as e:
        raise HTTPException(422, f"Modelo no válido: {e}")
    await asyncio.to_thread(lambda: request.app.state.supabase.table("wave_models").upsert(
        {"version": m["version"], "modelo": m, "medidas": medidas, "activo": activo}, on_conflict="version").execute())
    logger.info(f"🌊 Modelo de oleaje {m['version']} recibido: {'en uso' if activo else 'guardado, no reemplaza al vigente'}")
    return {"version": m["version"], "activo": activo}
