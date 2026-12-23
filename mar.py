"""
mar.py — v1.0
CNAT - Centro Nacional de Alerta de Tsunamis
Estado del mar: avisos de oleaje de la DHN, olas (NOAA) y nivel del mar de referencia
MICROHELP © 2026

- fetch_dhn_avisos:   avisos especiales publicados por la Marina (página oficial de la DHN)
- fetch_waves:        altura, período y dirección de ola mar afuera de cada puerto
                      (WAVEWATCH III de NOAA/NCEP, servido por PacIOOS, malla de 0.5°)
- backfill_reference: resumen horario del nivel del mar de 2025 a abril de 2026 (IOC),
                      para conocer lo normal sin El Niño. Se reanuda solo tras un reinicio.
"""

import re
import csv
import io
import math
import asyncio
import logging
import statistics
import unicodedata
from datetime import datetime, date, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("cnat.mar")

DHN_AVISOS_URL = "https://www.dhn.mil.pe/portal/avisos-especiales"
WW3_URL        = "https://pae-paha.pacioos.hawaii.edu/erddap/griddap/ww3_global.csv"
IOC_URL        = "http://www.ioc-sealevelmonitoring.org/service.php"
HEADERS        = {"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)"}

MESES = {m: i for i, m in enumerate(
    ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
     "setiembre", "octubre", "noviembre", "diciembre"], 1)}
MESES["septiembre"] = 9

# Puerto → (lat, lon) del mareógrafo; la ola se toma de la celda de mar más cercana del modelo
PUERTOS = {
    "tala2": (-4.58, -81.28), "paita": (-5.08, -81.11), "lobos": (-6.94, -80.72), "salav": (-8.23, -78.98),
    "chimb": (-9.08, -78.61), "chan":  (-11.58, -77.27), "call": (-12.07, -77.17), "pisco": (-13.82, -76.25),
    "sjuan": (-15.36, -75.16), "mata": (-17.00, -72.11), "ilom2": (-17.64, -71.35),
}

REF_DESDE = date(2025, 1, 1)
REF_HASTA = date(2026, 4, 11)
REF_DIAS  = 10


# ─── Avisos de la DHN ───

def _sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def fechas_validez(titulo):
    """'(Válido del 28 de noviembre al 04 de diciembre del 2026)' → (2026-11-28, 2026-12-04)"""
    t = _sin_tildes(titulo).lower()
    m = re.search(r"valido\s+del?\s+(\d{1,2})(?:\s+de\s+([a-z]+))?(?:\s+del?\s+(\d{4}))?\s+al?\s+(\d{1,2})\s+de\s+([a-z]+)(?:\s+del?\s+(\d{4}))?", t)
    if not m:
        return None, None
    d1, m1, a1, d2, m2, a2 = m.groups()
    mes2 = MESES.get(m2)
    mes1 = MESES.get(m1) if m1 else mes2
    if not mes1 or not mes2:
        return None, None
    if not a2:
        n  = re.search(r"\d+\s*-\s*(\d{2})\b", t)
        a2 = f"20{n.group(1)}" if n else None
    if not a2:
        return None, None
    a2 = int(a2)
    a1 = int(a1) if a1 else (a2 - 1 if mes1 > mes2 else a2)
    try:
        return date(a1, mes1, int(d1)), date(a2, mes2, int(d2))
    except ValueError:
        return None, None


def parse_dhn_avisos(html):
    soup, avisos = BeautifulSoup(html, "lxml"), {}
    for bloque in soup.select(".accordion > .position-relative"):
        cab, cont = bloque.select_one(".accordion-header"), bloque.select_one(".accordion-content")
        if not cab:
            continue
        titulo = re.sub(r"\s+", " ", cab.get_text(" ")).strip()
        tipo_m = re.search(r"\[(\w+)\]\s*$", titulo)
        titulo = re.sub(r"\s*\[\w+\]\s*$", "", titulo)
        tipo   = (tipo_m.group(1) if tipo_m else ("oleaje" if "OLEAJE" in titulo.upper() else "otro")).lower()
        n      = re.search(r"(\d+)\s*-\s*(\d{2})\b", titulo)
        numero = f"{int(n.group(1))}-{n.group(2)}" if n else None
        desde, hasta = fechas_validez(titulo)
        clave  = f"{tipo}-{numero}" if numero else f"{tipo}-{titulo[:60]}"
        if clave in avisos:
            continue
        avisos[clave] = {
            "id": clave, "tipo": tipo, "numero": numero, "titulo": titulo,
            "valido_desde": desde.isoformat() if desde else None,
            "valido_hasta": hasta.isoformat() if hasta else None,
            "texto": re.sub(r"\s+", " ", cont.get_text(" ")).strip() if cont else None,
            "actualizado": datetime.now(timezone.utc).isoformat(),
        }
    return list(avisos.values())


async def fetch_dhn_avisos(supabase, log_fetch):
    ini = datetime.now()
    try:
        async with httpx.AsyncClient(timeout=60, headers=HEADERS, follow_redirects=True) as c:
            r = await c.get(DHN_AVISOS_URL)
            r.raise_for_status()
        filas = await asyncio.to_thread(parse_dhn_avisos, r.text)
        if not filas:
            raise ValueError("la página no contiene avisos reconocibles")
        await asyncio.to_thread(lambda: supabase.table("dhn_avisos").upsert(filas, on_conflict="id").execute())
        await log_fetch("dhn_avisos", "success", len(filas), duration_ms=int((datetime.now() - ini).total_seconds() * 1000))
        logger.info(f"🌊 DHN: {len(filas)} avisos leídos")
    except Exception as e:
        logger.error(f"🌊 DHN avisos error: {e!r}")
        await log_fetch("dhn_avisos", "error", error=repr(e)[:300])


# ─── Olas (WAVEWATCH III) ───

def parse_ww3(texto):
    """CSV de ERDDAP → {puerto: {hora: fila}} con la celda de mar más cercana a cada puerto."""
    celdas = {}
    for f in list(csv.DictReader(io.StringIO(texto)))[1:]:   # la primera fila son las unidades
        try:
            h, t, d = float(f["Thgt"]), float(f["Tper"]), float(f["Tdir"])
        except (ValueError, TypeError):
            continue
        if any(math.isnan(x) for x in (h, t, d)):
            continue
        celdas.setdefault((float(f["latitude"]), float(f["longitude"]) - 360), {})[f["time"]] = (h, t, d)
    filas = []
    for code, (lat, lon) in PUERTOS.items():
        cerca = [c for c in celdas if abs(c[0] - lat) <= 1.1 and abs(c[1] - lon) <= 1.1]
        if not cerca:
            continue
        g = min(cerca, key=lambda c: (c[0] - lat) ** 2 + (c[1] - lon) ** 2)
        filas += [{"station_code": code, "valid_time": t, "height_m": round(v[0], 2), "peak_period_s": round(v[1], 1),
                   "direction_deg": round(v[2]), "grid_lat": g[0], "grid_lon": g[1],
                   "fetched_at": datetime.now(timezone.utc).isoformat()} for t, v in celdas[g].items()]
    return filas


async def fetch_waves(supabase, log_fetch):
    ini   = datetime.now()
    desde = (datetime.now(timezone.utc) - timedelta(hours=12)).strftime("%Y-%m-%dT%H:00:00Z")
    caja  = f"[({desde}):3:(last)][(0.0)][(-18.5):(-4.0)][(277.5):(289.0)]"
    try:
        async with httpx.AsyncClient(timeout=120, headers=HEADERS, follow_redirects=True) as c:
            r = await c.get(f"{WW3_URL}?" + ",".join(v + caja for v in ("Thgt", "Tper", "Tdir")))
            r.raise_for_status()
        filas = await asyncio.to_thread(parse_ww3, r.text)
        if not filas:
            raise ValueError("el modelo no devolvió celdas de mar")
        for i in range(0, len(filas), 500):
            await asyncio.to_thread(lambda b=filas[i:i + 500]: supabase.table("wave_forecast")
                                    .upsert(b, on_conflict="station_code,valid_time").execute())
        await log_fetch("ww3_olas", "success", len(filas), duration_ms=int((datetime.now() - ini).total_seconds() * 1000))
        logger.info(f"🌊 Olas: {len(filas)} registros")
    except Exception as e:
        logger.error(f"🌊 Olas error: {e!r}")
        await log_fetch("ww3_olas", "error", error=repr(e)[:300])


# ─── Nivel del mar de referencia ───

def resumen_horario(code, sensores, crudo):
    horas = {}
    for p in crudo:
        if p.get("sensor") not in sensores:
            continue
        try:
            v = float(p["slevel"])
        except (KeyError, TypeError, ValueError):
            continue
        if -50 < v < 50:
            horas.setdefault((p["sensor"], p["stime"][:13]), []).append(v)
    return [{"station_code": code, "sensor": s, "hour_start": h.replace(" ", "T") + ":00:00Z",
             "mean_m": round(statistics.fmean(v), 4), "median_m": round(statistics.median(v), 4), "n": len(v)}
            for (s, h), v in horas.items() if len(v) >= 10]


async def backfill_reference(supabase, estaciones):
    try:
        hechos = set()
        while True:
            lote = (supabase.table("sea_level_backfill_log").select("station_code,desde").is_("error", "null")
                    .order("station_code").order("desde").range(len(hechos), len(hechos) + 999).execute()).data or []
            hechos |= {(x["station_code"], x["desde"]) for x in lote}
            if len(lote) < 1000:
                break
        tareas, d = [], REF_DESDE
        while d < REF_HASTA:
            tareas += [(c, d) for c in estaciones if (c, d.isoformat()) not in hechos]
            d += timedelta(days=REF_DIAS)
        if not tareas:
            return
        logger.info(f"🌊 Referencia: {len(tareas)} tramos por descargar")
        async with httpx.AsyncClient(timeout=120, headers=HEADERS) as c:
            for code, d in tareas:
                fila = {"station_code": code, "desde": d.isoformat(), "horas": 0, "error": None}
                try:
                    r = await c.get(IOC_URL, params={
                        "query": "data", "code": code, "format": "json",
                        "timestart": f"{d}T00:00", "timestop": f"{min(d + timedelta(days=REF_DIAS), REF_HASTA)}T00:00"})
                    r.raise_for_status()
                    crudo = await asyncio.to_thread(r.json)
                    if crudo and isinstance(crudo[0], dict) and "error" in crudo[0]:
                        crudo = []
                    filas = await asyncio.to_thread(resumen_horario, code, estaciones[code], crudo)
                    if filas:
                        await asyncio.to_thread(lambda: supabase.table("sea_level_reference")
                                                .upsert(filas, on_conflict="station_code,sensor,hour_start").execute())
                    fila["horas"] = len(filas)
                except Exception as e:
                    fila["error"] = repr(e)[:300]
                await asyncio.to_thread(lambda: supabase.table("sea_level_backfill_log")
                                        .upsert(fila, on_conflict="station_code,desde").execute())
                await asyncio.sleep(1.5)  # sin ráfagas contra IOC
        logger.info("🌊 Referencia: completa")
    except Exception as e:
        logger.error(f"🌊 Referencia error: {e!r}")
