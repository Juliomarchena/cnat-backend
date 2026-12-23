"""
olas_comparacion.py — v1.2
CNAT · Comparación del aviso de oleaje de la DHN con dos modelos de olas. MICROHELP © 2026

- WW3:   WAVEWATCH III (Universidad de Hawái / PacIOOS, vientos GFS de la NOAA), 0.5°. Lo lee este servidor.
- MFWAM: modelo de Météo-France que distribuye Copernicus Marine, 0.083°. Lo lee GitHub Actions (olas_trabajo.py) y lo
         entrega por /api/olas/entrega (olas_entrega.py). Se guarda como «mfwam_cmems». Las filas «mfwam» son de la
         primera carga, por Open-Meteo: no se tocan ni se muestran.

Guarda, por zona del litoral y día de Lima, la altura de cada tramo de 6 horas dividida entre lo normal
(promedio de los años de referencia del mismo modelo, puerto y mes). El método está en el frontend:
docs/METODO_comparacion_oleaje_v1.2.txt. Es una comparación entre pronóstico y modelos, no con olas medidas.
"""

import csv
import io
import asyncio
import logging
import statistics
from collections import defaultdict
from datetime import datetime, date, timedelta, timezone

import httpx

logger = logging.getLogger("cnat.olas")

WW3_URL = "https://pae-paha.pacioos.hawaii.edu/erddap/griddap/ww3_global.csv"
HEADERS = {"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)"}
# Centro de la celda de mar de WW3 que CNAT usa para cada puerto; el mismo punto para los dos modelos
CELDAS = {
    "tala2": (-4.5, -81.5), "paita": (-5.0, -81.5), "lobos": (-7.0, -80.5), "salav": (-8.5, -79.0),
    "chimb": (-9.0, -79.0), "chan": (-11.5, -77.5), "call": (-12.0, -77.5), "pisco": (-14.0, -76.5), "sjuan": (-15.5, -75.0),
    "mata": (-17.0, -72.5), "ilom2": (-17.5, -71.5),
}
ZONAS = {"norte": ("tala2", "paita", "lobos", "salav"), "centro": ("chimb", "chan", "call", "pisco", "sjuan"), "sur": ("mata", "ilom2")}
NORMAL_ANIOS = {"ww3": (2022, 2025), "mfwam_cmems": (2023, 2025)}   # el archivo de Copernicus empieza el 01/11/2022
INICIO = date(2025, 11, 29)      # primer aviso con fechas de la serie continua


DESCARTE = timedelta(days=14)    # lo que tarda en volver a llenarse el mar del modelo tras un arranque en frío


def sin_arranques(serie):
    """El archivo de WW3 trae reinicios con el mar en calma (alturas de 0.01 m). Si la altura cae a menos de la mitad
    entre dos datos separados por 3 días o menos, se descartan ese dato y los 14 días siguientes."""
    out, previo, hasta = {}, None, None
    for h in sorted(serie):
        t, v = datetime.strptime(h[:13], "%Y-%m-%dT%H"), serie[h]
        if previo and t - previo[0] <= timedelta(days=3) and v < 0.5 * previo[1]:
            hasta = t + DESCARTE
        previo = (t, v)
        if not hasta or t >= hasta:
            out[h] = v
    return out


def en_lima(hora_utc):
    """'2026-12-22T05' (UTC) → (día de Lima, tramo de 6 horas 0-3)"""
    t = datetime.strptime(hora_utc[:13], "%Y-%m-%dT%H") - timedelta(hours=5)
    return t.date(), t.hour // 6


def normales(serie, anios):
    """{hora: altura} → {mes: (promedio, n)} con los años de referencia"""
    m = defaultdict(list)
    for h, v in serie.items():
        d, _ = en_lima(h)
        if anios[0] <= d.year <= anios[1]:
            m[d.month].append(v)
    return {k: (statistics.fmean(v), len(v)) for k, v in m.items()}


def razones_por_zona(series, normal):
    """{puerto: {hora: altura}} y {puerto: {mes: promedio}} → {(zona, día): ([4 razones], puertos)}"""
    tramos = defaultdict(list)
    for p, serie in series.items():
        for h, v in serie.items():
            d, t = en_lima(h)
            tramos[(p, d, t)].append(v)
    dias = {d for _, d, _ in tramos}
    out = {}
    for z, puertos in ZONAS.items():
        for d in dias:
            fila, usados = [], set()
            for t in range(4):
                r = []
                for p in puertos:
                    v, n = tramos.get((p, d, t)), normal.get(p, {}).get(d.month)
                    if v and n:
                        r.append(statistics.fmean(v) / n)
                        usados.add(p)
                fila.append(round(statistics.median(r), 3) if r else None)
            if usados:
                out[(z, d)] = (fila, len(usados))
    return out


async def _ww3(c, lat, lon, desde, hasta):
    q = f"Thgt[({desde}T05:00:00Z):3:({hasta}T04:00:00Z)][(0.0)][({lat})][({360 + lon})]"
    r = await c.get(f"{WW3_URL}?{q}")
    r.raise_for_status()
    out = {}
    for f in list(csv.DictReader(io.StringIO(r.text)))[1:]:
        try:
            v = float(f["Thgt"])
        except (TypeError, ValueError):
            continue
        if v == v:
            out[f["time"][:13]] = v
    return out


def periodos_por_zona(series):
    """{puerto: {hora: período}} → {(zona, día): [4 períodos]}, mediana de los puertos"""
    tramos = defaultdict(list)
    for p, serie in series.items():
        for h, v in serie.items():
            tramos[(p, *en_lima(h))].append(v)
    out = {}
    for z, puertos in ZONAS.items():
        for d in {d for _, d, _ in tramos}:
            fila = [[statistics.fmean(tramos[(p, d, t)]) for p in puertos if (p, d, t) in tramos] for t in range(4)]
            out[(z, d)] = [round(statistics.median(x), 1) if x else None for x in fila]
    return out


async def _ww3_todo(desde, hasta, puertos):
    out = {}
    async with httpx.AsyncClient(timeout=180, headers=HEADERS, follow_redirects=True) as c:
        for p in puertos:
            s, a = {}, desde
            while a < hasta:         # de año en año: el servidor de Hawái tarda más de un minuto por pedido
                b = min(date(a.year + 1, 1, 1), hasta)
                s.update(await _ww3(c, *CELDAS[p], a, b))
                a = b
                await asyncio.sleep(2)
            out[p] = {h: (v, None) for h, v in s.items()}
    return out


async def guardar_dias(supabase, filas):
    for i in range(0, len(filas), 500):
        lote = filas[i:i + 500]
        subir = lambda b: supabase.table("wave_model_zone_day").upsert(b, on_conflict="modelo,zona,dia").execute()
        try:
            await asyncio.to_thread(subir, lote)
        except Exception as e:
            if "periodos" not in str(e):
                raise
            logger.warning("🌊 Falta la migración mar_v2_1_periodo_oleaje: se guarda sin el período")
            for f in filas:
                f.pop("periodos", None)
            await asyncio.to_thread(subir, lote)


async def lo_que_hay(supabase, modelo):
    """({puerto: {mes: altura normal}}, último día guardado o None)"""
    q = lambda: supabase.table("wave_model_normal").select("station_code,mes,normal_m").eq("modelo", modelo).limit(500).execute()
    normal = defaultdict(dict)
    for f in (await asyncio.to_thread(q)).data or []:
        normal[f["station_code"]][int(f["mes"])] = float(f["normal_m"])
    q = lambda: (supabase.table("wave_model_zone_day").select("dia").eq("modelo", modelo).eq("origen", "servidor")
                 .order("dia", desc=True).limit(1).execute())
    dias = (await asyncio.to_thread(q)).data
    return normal, date.fromisoformat(dias[0]["dia"]) if dias else None


async def calcular(modelo, leer, normal, ultimo):
    """La primera vez calcula lo normal y todo el periodo; luego solo los últimos 6 días. → (filas de normales nuevas, filas de días)"""
    hoy, anios = (datetime.now(timezone.utc) - timedelta(hours=5)).date(), NORMAL_ANIOS[modelo]
    desde  = max(INICIO, ultimo - timedelta(days=5)) if ultimo else INICIO
    normal = {p: dict(normal.get(p, {})) for p in CELDAS}
    nuevas, faltan = [], [p for p in CELDAS if len(normal[p]) < 12]
    if faltan:
        for p, s in (await leer(date(anios[0], 1, 1), date(anios[1] + 1, 1, 1), faltan)).items():
            n = normales(sin_arranques({h: v[0] for h, v in s.items()}), anios)
            if len(n) < 12:
                raise RuntimeError(f"{modelo}: {p} no tiene los 12 meses de referencia")
            nuevas += [{"modelo": modelo, "station_code": p, "mes": m, "normal_m": round(v, 4), "n": k, "desde": anios[0], "hasta": anios[1]}
                       for m, (v, k) in sorted(n.items())]
            normal[p] = {m: round(v, 4) for m, (v, _) in n.items()}
    # se lee desde 17 días antes para reconocer un arranque en frío reciente
    crudo   = await leer(desde - timedelta(days=17), hoy + timedelta(days=1), list(CELDAS))
    alturas = {p: sin_arranques({h: v[0] for h, v in s.items()}) for p, s in crudo.items()}
    per     = periodos_por_zona({p: {h: v[1] for h, v in s.items() if v[1] and h in alturas[p]} for p, s in crudo.items()})
    filas = []
    for (z, d), (r, n) in sorted(razones_por_zona(alturas, normal).items()):
        if desde <= d <= hoy:
            f = {"modelo": modelo, "zona": z, "dia": d.isoformat(), "razones": r, "n_puertos": n, "origen": "servidor",
                 "resolucion": 0.001, "actualizado": datetime.now(timezone.utc).isoformat()}
            if per:
                f["periodos"] = per.get((z, d))
            filas.append(f)
    return nuevas, filas


async def actualizar_comparacion(supabase):
    """WAVEWATCH III, cada 12 horas."""
    ini = datetime.now()
    try:
        nuevas, filas = await calcular("ww3", _ww3_todo, *await lo_que_hay(supabase, "ww3"))
        if nuevas:
            await asyncio.to_thread(lambda: supabase.table("wave_model_normal").upsert(nuevas, on_conflict="modelo,station_code,mes").execute())
        await guardar_dias(supabase, filas)
        logger.info(f"🌊 Comparación de oleaje, ww3: {len(filas)} filas en {(datetime.now() - ini).total_seconds():.0f} s")
    except Exception as e:
        logger.error(f"🌊 Comparación de oleaje, ww3: {e!r}")
