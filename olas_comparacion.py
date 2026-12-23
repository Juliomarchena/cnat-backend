"""
olas_comparacion.py — v1.0
CNAT · Comparación del aviso de oleaje de la DHN con dos modelos de olas. MICROHELP © 2026

- WW3:   WAVEWATCH III (Universidad de Hawái / PacIOOS, vientos GFS de la NOAA), 0.5°. Libre.
- MFWAM: modelo de Météo-France que distribuye Copernicus Marine, 0.08°, leído por Open-Meteo.
         El acceso gratuito de Open-Meteo es SOLO para uso no comercial: queda apagado hasta que
         exista OLAS_MFWAM=gratis_no_comercial o una llave de pago en OPEN_METEO_KEY.

Guarda, por zona del litoral y día de Lima, la altura de cada tramo de 6 horas dividida entre lo normal
(promedio de 2022-2025 del mismo modelo, puerto y mes). El método está en el frontend:
docs/METODO_comparacion_oleaje_v1.1.txt. Es una comparación entre pronóstico y modelos, no con olas medidas.
"""

import os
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
NORMAL_ANIOS = (2022, 2025)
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


def normales(serie):
    """{hora: altura} → {mes: (promedio, n)} con los años de referencia"""
    m = defaultdict(list)
    for h, v in serie.items():
        d, _ = en_lima(h)
        if NORMAL_ANIOS[0] <= d.year <= NORMAL_ANIOS[1]:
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


async def _mfwam(c, lat, lon, desde, hasta):
    llave = os.getenv("OPEN_METEO_KEY")
    base  = "https://customer-marine-api.open-meteo.com" if llave else "https://marine-api.open-meteo.com"
    p = {"latitude": lat, "longitude": lon, "hourly": "wave_height", "models": "meteofrance_wave",
         "start_date": desde.isoformat(), "end_date": hasta.isoformat(), "cell_selection": "sea"}
    if llave:
        p["apikey"] = llave
    r = await c.get(f"{base}/v1/marine", params=p)
    r.raise_for_status()
    j = r.json()["hourly"]
    return {t[:13]: v for t, v in zip(j["time"], j["wave_height"]) if v is not None and (int(t[11:13]) - 5) % 3 == 0}


def modelos_activos():
    m = {"ww3": _ww3}
    if os.getenv("OPEN_METEO_KEY") or os.getenv("OLAS_MFWAM") == "gratis_no_comercial":
        m["mfwam"] = _mfwam
    return m


async def actualizar_comparacion(supabase):
    """La primera vez calcula lo normal (2022-2025) y todo el periodo; luego solo los últimos 6 días."""
    ini, hoy = datetime.now(), (datetime.now(timezone.utc) - timedelta(hours=5)).date()
    total = 0
    try:
        async with httpx.AsyncClient(timeout=180, headers=HEADERS, follow_redirects=True) as c:
            for modelo, leer in modelos_activos().items():
                q = lambda: supabase.table("wave_model_normal").select("station_code,mes,normal_m").eq("modelo", modelo).limit(500).execute()
                normal = defaultdict(dict)
                for f in (await asyncio.to_thread(q)).data or []:
                    normal[f["station_code"]][f["mes"]] = float(f["normal_m"])
                q = lambda: (supabase.table("wave_model_zone_day").select("dia").eq("modelo", modelo).eq("origen", "servidor")
                             .order("dia", desc=True).limit(1).execute())
                ultimo = (await asyncio.to_thread(q)).data
                desde  = date.fromisoformat(ultimo[0]["dia"]) - timedelta(days=5) if ultimo else INICIO
                series = {}
                for p, (lat, lon) in CELDAS.items():
                    if len(normal[p]) < 12:
                        s = {}
                        for a in range(NORMAL_ANIOS[0], NORMAL_ANIOS[1] + 1):
                            s.update(await leer(c, lat, lon, date(a, 1, 1), date(a + 1, 1, 1)))
                            await asyncio.sleep(4)
                        filas = [{"modelo": modelo, "station_code": p, "mes": m, "normal_m": round(v, 4), "n": n,
                                  "desde": NORMAL_ANIOS[0], "hasta": NORMAL_ANIOS[1]} for m, (v, n) in normales(sin_arranques(s)).items()]
                        await asyncio.to_thread(lambda b=filas: supabase.table("wave_model_normal")
                                                .upsert(b, on_conflict="modelo,station_code,mes").execute())
                        normal[p] = {f["mes"]: f["normal_m"] for f in filas}
                    # se lee desde 17 días antes para reconocer un arranque en frío reciente
                    series[p] = sin_arranques(await leer(c, lat, lon, desde - timedelta(days=17), hoy + timedelta(days=1)))
                    await asyncio.sleep(1)
                filas = [{"modelo": modelo, "zona": z, "dia": d.isoformat(), "razones": r, "n_puertos": n, "origen": "servidor",
                          "resolucion": 0.001, "actualizado": datetime.now(timezone.utc).isoformat()}
                         for (z, d), (r, n) in razones_por_zona(series, normal).items() if desde <= d <= hoy]
                for i in range(0, len(filas), 500):
                    await asyncio.to_thread(lambda b=filas[i:i + 500]: supabase.table("wave_model_zone_day")
                                            .upsert(b, on_conflict="modelo,zona,dia").execute())
                total += len(filas)
        logger.info(f"🌊 Comparación de oleaje: {total} filas en {(datetime.now() - ini).total_seconds():.0f} s")
    except Exception as e:
        logger.error(f"🌊 Comparación de oleaje error: {e!r}")
