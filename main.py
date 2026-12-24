"""
CNAT - Centro Nacional de Alerta de Tsunamis
Backend de ingesta de datos en tiempo real
MICROHELP © 2026

Incluye: Mapa Mareográfico del Pacífico (IOC/SLSMF API v2)

============================================================
FASE 1 (19/05/2026): Clasificación oficial DHN
- Se agrega dhn_classifier (módulo nuevo)
- Cada sismo se clasifica también según la matriz oficial DHN
- Campo severity legacy se mantiene para compatibilidad

FASE 2 (22/05/2026): Escucha Social Inteligente
- news_raw: almacena noticias crudas con fuente, fecha y hora exactas
- news_summaries: resúmenes diarios generados por Claude API
- Scrapers RSS ampliados: BBC, NYT Español, Washington Post
- Scheduler diario para generación automática de resumen
- ARIA/VIGÍA consulta news_summaries en sus reportes
- fetch_mode en sources: realtime | daily | pending

FASE 3 (27/05/2026): IGP Twitter Filtered Stream
- igp_stream.py: módulo independiente que escucha @Sismos_Peru_IGP
- Tabla igp_tweets en Supabase
- Panel de tweets IGP en dashboard
============================================================
"""

import os
import json
import time
import hashlib
import logging
from datetime import datetime, timezone, timedelta
from contextlib import asynccontextmanager
import asyncio
from igp_stream import start_igp_stream
from telegram_igp import fetch_telegram_igp
from igp_web import fetch_igp_web
from fuentes_pacifico import (fetch_pacifico, sin_duplicados, marcar_vigentes, fuente_en_linea,
                              marcar_fuente, clasificar_boletin_noaa)
from avisos_telegram import ciclo_telegram, activo as telegram_activo
from noticias_desbordes import barrer_noticias
from olas_estimacion import actualizar_estimacion, actualizar_medida, actualizar_salida, router as olas_router
from mar import fetch_dhn_avisos, fetch_waves, backfill_reference, evaluar_nivel_mar, resumen_mar

import httpx
import feedparser
from bs4 import BeautifulSoup
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from auth import get_current_user, require_admin, load_jwks
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from supabase import create_client, Client
from dotenv import load_dotenv

# ─── [FASE 1] Import del clasificador oficial DHN ───
from dhn_classifier import classify_dhn, dhn_to_severity

load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("cnat")

# ─── Config ───
SUPABASE_URL      = os.getenv("SUPABASE_URL")
SUPABASE_KEY      = os.getenv("SUPABASE_KEY") or os.getenv("SUPABASE_SERVICE_KEY")  # nombre antiguo de render.yaml
IOC_API_KEY       = os.getenv("IOC_API_KEY", "")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
MODELO_RESUMEN    = os.getenv("MODELO_RESUMEN", "claude-sonnet-5-6")  # resumen diario VIGÍA
supabase: Client  = None

HTTP_TIMEOUT = 30
scheduler    = AsyncIOScheduler()

# ─── IOC API v2 Config ───
IOC_V2_BASE = "https://api.ioc-sealevelmonitoring.org/v2"

def get_ioc_headers():
    return {"X-API-KEY": IOC_API_KEY, "Accept": "application/json"}

# ─── Filtro Pacífico ───
PACIFIC_ZONES = [
    {"lon_min": -180, "lon_max": -70,  "lat_min": -60, "lat_max": 65},
    {"lon_min":  100, "lon_max":  180, "lat_min": -60, "lat_max": 65},
]

def is_in_pacific(lat: float, lon: float) -> bool:
    for zone in PACIFIC_ZONES:
        if (zone["lon_min"] <= lon <= zone["lon_max"] and
                zone["lat_min"] <= lat <= zone["lat_max"]):
            return True
    return False


# ─── Helpers ───
def make_id(*parts):
    raw = "-".join(str(p) for p in parts)
    return hashlib.md5(raw.encode()).hexdigest()[:16]


def classify_severity(mag, depth):
    """
    Función legacy de clasificación por severity.
    [FASE 1]: Se mantiene para compatibilidad con frontend existente.
    La clasificación oficial DHN se hace ahora en classify_dhn() del módulo dhn_classifier.
    """
    if mag >= 7.5 and depth <= 60:
        return "critical"
    if mag >= 7.0 and depth <= 100:
        return "warning"
    if mag >= 6.5 and depth <= 70:
        return "warning"
    if mag >= 6.0 and depth <= 100:
        return "moderate"
    if mag >= 4.5:
        return "moderate"
    return "normal"


# ─── [FASE 1] Helper para construir record con clasificación DHN ───
def build_earthquake_record(eq_id, source_id, magnitude, depth_km, latitude, longitude,
                            place, event_time, tsunami_flag=0, alert_level=None,
                            raw_data=None):
    mag   = float(magnitude)
    depth = float(depth_km)
    lat   = float(latitude)
    lon   = float(longitude)

    dhn_result = classify_dhn(mag, depth, lat, lon)

    record = {
        "id":         eq_id,
        "source_id":  source_id,
        "magnitude":  round(mag, 1),
        "depth_km":   round(depth, 1),
        "latitude":   round(lat, 6),
        "longitude":  round(lon, 6),
        "place":      place or "",
        "event_time": event_time,
        "severity":   classify_severity(mag, depth),
        "dhn_level":  dhn_result["dhn_level"],
        "dhn_reason": dhn_result["dhn_reason"],
        "is_local":   dhn_result["is_local"],
    }

    if tsunami_flag is not None:
        record["tsunami_flag"] = tsunami_flag
    if alert_level is not None:
        record["alert_level"] = alert_level
    if raw_data is not None:
        record["raw_data"] = raw_data

    return record


# Fuentes cuyo lector solo escribía en el registro: su letrero se actualiza aquí
LETRERO_DESDE_LOG = {"dhn_avisos", "ww3_olas", "ioc_peru_tide", "ioc_v2"}


async def log_fetch(source_id, status, records=0, error=None, duration_ms=0):
    try:
        supabase.table("fetch_log").insert({
            "source_id":       source_id,
            "status":          status,
            "records_fetched": records,
            "error_message":   error,
            "duration_ms":     duration_ms
        }).execute()
    except Exception as e:
        logger.error(f"Error logging fetch for {source_id}: {e}")
    if source_id in LETRERO_DESDE_LOG:
        marcar_fuente(supabase, source_id, ok=status == "success")


async def update_source_status(source_id, status="active"):
    try:
        supabase.table("sources").update({
            "status":     status,
            "last_fetch": datetime.now(timezone.utc).isoformat()
        }).eq("id", source_id).execute()
    except Exception as e:
        logger.error(f"Error updating source {source_id}: {e}")


# ═══════════════════════════════════════════
#  FETCHERS - Fuentes con API/datos estructurados
# ═══════════════════════════════════════════

# ─── 1. USGS Earthquakes ───
async def fetch_usgs():
    source_id = "usgs"
    start = time.time()
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.get("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_week.geojson")
            r.raise_for_status()
            data = r.json()

        records = []
        for feature in data.get("features", []):
            props  = feature["properties"]
            coords = feature["geometry"]["coordinates"]
            eq_id  = feature.get("id", make_id("usgs", props.get("time")))
            mag    = props.get("mag") or 0
            depth  = coords[2] if len(coords) > 2 else 0

            record = build_earthquake_record(
                eq_id=eq_id, source_id=source_id,
                magnitude=mag, depth_km=depth,
                latitude=coords[1], longitude=coords[0],
                place=props.get("place", ""),
                event_time=datetime.fromtimestamp(props["time"] / 1000, tz=timezone.utc).isoformat(),
                tsunami_flag=props.get("tsunami", 0),
                alert_level=props.get("alert"),
                raw_data=json.dumps(props),
            )
            records.append(record)

        if records:
            supabase.table("earthquakes").upsert(records, on_conflict="id").execute()

        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "success", len(records), duration_ms=duration)
        await update_source_status(source_id)
        logger.info(f"USGS: {len(records)} earthquakes fetched")

    except Exception as e:
        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
        await update_source_status(source_id, "error")
        logger.error(f"USGS error: {e}")


# ─── 2. PTWC Tsunami Alerts ───
async def fetch_ptwc():
    source_id = "ptwc"
    start = time.time()
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.get("https://www.tsunami.gov/events/xml/PHEBAtom.xml")
            r.raise_for_status()

        feed    = feedparser.parse(r.text)
        records = []

        for entry in feed.entries:
            alert_id    = make_id("ptwc", entry.get("id", entry.get("title", "")))
            title       = entry.get("title", "")
            summary     = entry.get("summary", "")
            updated     = entry.get("updated", "")
            severity, alert_type = clasificar_boletin_noaa(title, summary)

            records.append({
                "id":         alert_id,
                "source_id":  source_id,
                "alert_type": alert_type,
                "title":      title[:500] if title else "PTWC Bulletin",
                "message":    summary[:2000] if summary else "",
                "issued_at":  updated or datetime.now(timezone.utc).isoformat(),
                "severity":   severity,
                "raw_data":   json.dumps({"title": title, "links": [l.get("href") for l in entry.get("links", [])]}),
            })

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r2 = await client.get("https://www.tsunami.gov/events/xml/PAAQAtom.xml")
            if r2.status_code == 200:
                feed2 = feedparser.parse(r2.text)
                for entry in feed2.entries:
                    alert_id    = make_id("ntwc", entry.get("id", entry.get("title", "")))
                    title       = entry.get("title", "")
                    summary     = entry.get("summary", "")
                    severity, alert_type = clasificar_boletin_noaa(title, summary)

                    records.append({
                        "id":         alert_id,
                        "source_id":  source_id,
                        "alert_type": alert_type,
                        "title":      title[:500] if title else "NTWC Bulletin",
                        "message":    summary[:2000] if summary else "",
                        "issued_at":  entry.get("updated", datetime.now(timezone.utc).isoformat()),
                        "severity":   severity,
                        "raw_data":   json.dumps({"title": title}),
                    })

        if records:
            # El mismo boletín llega por PHEB y PAAQ con ids distintos: una copia por clave natural (gana PHEB)
            unique_records = {}
            for rec in records:
                unique_records.setdefault((rec["source_id"], rec["issued_at"], rec["title"]), rec)
            records = list(unique_records.values())
            try:
                supabase.table("tsunami_alerts").upsert(records, on_conflict="id").execute()
            except Exception as e:
                # Choque con la clave única natural: reintento uno a uno para no perder el resto del lote
                logger.warning(f"PTWC batch upsert failed, retrying per alert: {e}")
                for rec in records:
                    try:
                        supabase.table("tsunami_alerts").upsert([rec], on_conflict="id").execute()
                    except Exception as e2:
                        logger.warning(f"PTWC alert {rec['id']} skipped: {e2}")

        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "success", len(records), duration_ms=duration)
        await update_source_status(source_id)
        logger.info(f"PTWC: {len(records)} alerts fetched")

    except Exception as e:
        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
        await update_source_status(source_id, "error")
        logger.error(f"PTWC error: {e}")


# ─── 3. NDBC DART Buoy Data ───
async def fetch_ndbc_dart():
    source_id     = "ndbc"
    start         = time.time()
    # 32412/32301/32302 retiradas por NOAA; 32411/43412 sin datos DART en tiempo real (activestations.xml, oct-2026)
    dart_stations = ["32413", "43413", "32401", "32402", "32403", "32404"]
    total_records = 0

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            for station_id in dart_stations:
                try:
                    url = f"https://www.ndbc.noaa.gov/data/realtime2/{station_id}.dart"
                    r   = await client.get(url)
                    if r.status_code != 200:
                        logger.warning(f"DART station {station_id}: HTTP {r.status_code}")
                        continue

                    lines = r.text.strip().split("\n")
                    if len(lines) < 3:
                        continue

                    readings = []
                    # 120 líneas: 30 min en modo evento de 15 s, 2 h a 1 min, 30 h en modo normal
                    for line in lines[2:122]:
                        parts = line.split()
                        if len(parts) < 8:
                            continue
                        try:
                            yy, mm, dd, hh, mn, ss = parts[0:6]
                            t_type = parts[6]
                            height = float(parts[7])
                            year   = 2000 + int(yy) if int(yy) < 100 else int(yy)
                            reading_time = datetime(year, int(mm), int(dd), int(hh), int(mn), int(ss), tzinfo=timezone.utc)
                            readings.append({
                                "station_id":     station_id,
                                "reading_time":   reading_time.isoformat(),
                                "water_level_mm": height,
                                "anomaly_mm":     0,
                                "is_event_mode":  t_type in ("2", "3"),
                            })
                        except (ValueError, IndexError):
                            continue

                    if readings:
                        # El .dart siempre trae las 10 últimas lecturas: upsert idempotente, solo entran las nuevas
                        result = (supabase.table("buoy_readings")
                                  .upsert(readings, on_conflict="station_id,reading_time", ignore_duplicates=True)
                                  .execute())
                        total_records += len(result.data or [])
                        # Lectura ya guardada que pasó a modo evento: solo false -> true, nunca al revés
                        event_times = [datetime.fromisoformat(r["reading_time"]).strftime("%Y-%m-%dT%H:%M:%SZ")
                                       for r in readings if r["is_event_mode"]]
                        if event_times:
                            (supabase.table("buoy_readings")
                             .update({"is_event_mode": True})
                             .eq("station_id", station_id)
                             .in_("reading_time", event_times)
                             .eq("is_event_mode", False)
                             .execute())
                        is_event = any(r["is_event_mode"] for r in readings)
                        status   = "alert" if is_event else "normal"
                        supabase.table("buoy_stations").update({"status": status}).eq("id", station_id).execute()

                except Exception as e:
                    logger.warning(f"DART station {station_id} error: {e}")
                    continue

        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "success", total_records, duration_ms=duration)
        await update_source_status(source_id)
        logger.info(f"NDBC DART: {total_records} readings from {len(dart_stations)} stations")

    except Exception as e:
        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
        await update_source_status(source_id, "error")
        logger.error(f"NDBC error: {e}")


# ─── 4. EMSC (Centro Sismológico Euro-Mediterráneo, FDSN) — Chile y alrededores ───
# Sustituye a chilealerta.com (API retirada, 404) y a IRIS (fdsnws-event retirado).
async def fetch_emsc():
    source_id = "emsc"
    start     = time.time()
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            r = await client.get("https://www.seismicportal.eu/fdsnws/event/1/query", params={
                "format": "json", "minlat": -56, "maxlat": -17, "minlon": -80, "maxlon": -66,
                "minmag": 3.5, "limit": 30, "orderby": "time",
            })
            r.raise_for_status()
            data = r.json()

        records = []
        for f in data.get("features", []):
            try:
                s      = f["properties"]
                record = build_earthquake_record(
                    eq_id=make_id("emsc", f.get("id")), source_id=source_id,
                    magnitude=s.get("mag") or 0, depth_km=s.get("depth") or 0,
                    latitude=s.get("lat", 0), longitude=s.get("lon", 0),
                    place=s.get("flynn_region", ""),
                    event_time=s.get("time", "").replace("Z", "+00:00"),
                )
                records.append(record)
            except (ValueError, TypeError, KeyError):
                continue

        if records:
            supabase.table("earthquakes").upsert(records, on_conflict="id").execute()

        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "success", len(records), duration_ms=duration)
        await update_source_status(source_id)
        logger.info(f"EMSC: {len(records)} earthquakes fetched")

    except Exception as e:
        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
        await update_source_status(source_id, "error")
        logger.error(f"EMSC error: {e}")


# ═══════════════════════════════════════════
#  [FASE 2] ESCUCHA SOCIAL -- RSS NOTICIAS
#  Guarda en news_raw Y news (legacy)
#  Fuentes: BBC Mundo, NYT Español, Washington Post
# ═══════════════════════════════════════════

KEYWORDS_SEISMICOS = [
    "tsunami", "sismo", "terremoto", "earthquake", "volcán", "erupción",
    "maremoto", "meteorito", "asteroide", "nivel del mar", "sea level",
    "deslizamiento", "landslide", "alerta", "alarma", "temblor", "réplica",
    "aftershock", "seísmo", "tectónica", "magma", "lava", "ceniza volcánica",
]

RSS_SOURCES_DAILY = [
    ("bbc",  "https://feeds.bbci.co.uk/mundo/rss.xml",             "BBC Mundo"),
    # nyt retirada: el RSS de NYT en Español responde 404 (oct-2026)
    # wapo retirada: feeds.washingtonpost.com responde 502 de forma sostenida (oct-2026)
]


async def fetch_news_rss():
    """
    [FASE 2] Fetcher de noticias RSS diario.
    Guarda artículos relevantes en:
    - news_raw (nueva tabla con fuente, fecha/hora exactas)
    - news (tabla legacy -- compatibilidad frontend)
    """
    for source_id, url, source_name in RSS_SOURCES_DAILY:
        start = time.time()
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
                r = await client.get(url)
                r.raise_for_status()

            feed         = feedparser.parse(r.text)
            records_raw  = []
            records_news = []
            fetched_at   = datetime.now(timezone.utc).isoformat()

            for entry in feed.entries[:50]:
                title    = entry.get("title", "")
                summary  = entry.get("summary", "") or entry.get("description", "")
                combined = (title + " " + summary).lower()

                if not any(kw in combined for kw in KEYWORDS_SEISMICOS):
                    continue

                news_id   = make_id(source_id, entry.get("link", title))
                relevance = "warning" if any(
                    kw in combined for kw in ["tsunami", "terremoto", "alarma", "maremoto"]
                ) else "info"

                found_keywords = [kw for kw in KEYWORDS_SEISMICOS if kw in combined]

                published_raw = entry.get("published", entry.get("updated", ""))
                try:
                    import email.utils
                    published_dt = email.utils.parsedate_to_datetime(published_raw).isoformat()
                except Exception:
                    published_dt = fetched_at

                records_raw.append({
                    "id":           news_id,
                    "source_id":    source_id,
                    "title":        title[:500],
                    "url":          entry.get("link", ""),
                    "published_at": published_dt,
                    "fetched_at":   fetched_at,
                    "content":      summary[:2000],
                    "keywords":     found_keywords[:10],
                    "relevance":    relevance,
                    "processed":    False,
                })

                records_news.append({
                    "id":           news_id,
                    "source_id":    source_id,
                    "title":        title[:500],
                    "summary":      summary[:1000],
                    "url":          entry.get("link", ""),
                    "published_at": published_dt,
                    "relevance":    relevance,
                })

            if records_raw:
                supabase.table("news_raw").upsert(records_raw, on_conflict="id").execute()
            if records_news:
                supabase.table("news").upsert(records_news, on_conflict="id").execute()

            duration = int((time.time() - start) * 1000)
            await log_fetch(source_id, "success", len(records_raw), duration_ms=duration)
            await update_source_status(source_id)
            logger.info(f"[FASE 2] {source_name}: {len(records_raw)} artículos relevantes guardados en news_raw")

        except Exception as e:
            duration = int((time.time() - start) * 1000)
            await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
            await update_source_status(source_id, "error")
            logger.error(f"[FASE 2] News {source_id} ({source_name}) error: {e}")


# ═══════════════════════════════════════════
#  [FASE 2] RESUMEN DIARIO INTELIGENTE
# ═══════════════════════════════════════════

def texto_de_respuesta(data: dict) -> str:
    """Junta el texto de la respuesta de Claude.
    Los modelos nuevos pueden devolver primero un bloque de razonamiento
    ("thinking") sin campo "text"; por eso no se lee content[0]["text"]."""
    motivo = data.get("stop_reason")
    if motivo in ("refusal", "max_tokens"):
        raise ValueError(f"Respuesta de Claude incompleta (stop_reason={motivo})")
    texto = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text").strip()
    if not texto:
        raise ValueError("Claude no devolvió texto")
    return texto


async def generate_daily_news_summary():
    logger.info("📰 Generando resumen diario de noticias con Claude...")
    start        = time.time()
    now          = datetime.now(timezone.utc)
    period_end   = now
    period_start = now - timedelta(hours=24)

    try:
        result = (
            supabase.table("news_raw")
            .select("title, content, url, published_at, source_id, keywords, relevance")
            .gte("fetched_at", period_start.isoformat())
            .order("published_at", desc=True)
            .limit(50)
            .execute()
        )
        articles = result.data or []

        if not articles:
            logger.info("📰 Sin artículos nuevos en las últimas 24h -- resumen omitido")
            return

        articles_text = ""
        sources_used  = {}
        for i, a in enumerate(articles, 1):
            src = a.get("source_id", "desconocida")
            sources_used[src] = sources_used.get(src, 0) + 1
            pub = a.get("published_at", "")[:16].replace("T", " ")
            kws = ", ".join(a.get("keywords", [])[:5])
            articles_text += (
                f"\n[{i}] FUENTE: {src.upper()} | FECHA: {pub} | RELEVANCIA: {a.get('relevance','info').upper()}\n"
                f"TITULAR: {a.get('title','')}\n"
                f"RESUMEN: {a.get('content','')[:400]}\n"
                f"PALABRAS CLAVE: {kws}\n"
                f"URL: {a.get('url','')}\n"
            )

        sources_list = [{"source": k, "articles": v} for k, v in sources_used.items()]
        period_label = f"{period_start.strftime('%d/%m/%Y %H:%M')} – {period_end.strftime('%d/%m/%Y %H:%M')} UTC"

        prompt = f"""Eres VIGÍA, sistema de inteligencia de noticias del CNAT (Centro Nacional de Alerta de Tsunamis) de la Marina de Guerra del Perú.

Analiza los siguientes {len(articles)} artículos capturados en las últimas 24 horas ({period_label}) y genera un resumen ejecutivo ESTRICTAMENTE enfocado en riesgos sísmicos y oceánicos.

ARTÍCULOS:
{articles_text}

REGLAS ESTRICTAS:
1. SOLO desarrolla noticias directamente relacionadas con: sismos, terremotos, tsunamis, volcanes, erupciones, maremotos, nivel del mar, alertas oceánicas, actividad tectónica.
2. Si hay noticias de salud, política, economía, deportes u otros temas: menciónalas en UNA sola línea como "Se detectaron X noticias sin relevancia sísmica (salud pública, política, etc.)". NO las desarrolles.
3. Si NO hay noticias sísmicas relevantes: indícalo claramente en una línea: "Sin eventos sísmicos o tsunamis destacados en el período analizado."
4. Máximo 250 palabras en total.
5. Menciona fuente y fecha solo para eventos sísmicos.
6. Termina con una línea de conclusión operativa para el oficial de guardia.
7. Nivel de alerta: NORMAL si no hay eventos sísmicos, VIGILANCIA si hay sismos menores, ELEVADO si hay sismos M5+ o alertas de tsunami.

Formato de respuesta (JSON estricto, sin texto fuera del JSON):
{{
  "resumen": "texto del resumen ejecutivo",
  "nivel_alerta": "NORMAL|VIGILANCIA|ELEVADO",
  "highlights": [
    {{"evento": "descripción breve", "fuente": "nombre fuente", "fecha": "dd/mm/yyyy HH:MM", "url": "url"}}
  ],
  "conclusion_operativa": "una sola frase para el oficial de guardia"
}}"""

        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key":         ANTHROPIC_API_KEY,
                    "anthropic-version": "2023-06-01",
                    "content-type":      "application/json",
                },
                json={
                    "model":      MODELO_RESUMEN,
                    "max_tokens": 8000,  # incluye el razonamiento del modelo
                    "output_config": {"effort": "low"},
                    "messages":   [{"role": "user", "content": prompt}],
                }
            )
            if response.status_code >= 400:
                raise RuntimeError(f"Claude API {response.status_code}: {response.text[:300]}")
            claude_data = response.json()

        raw_text = texto_de_respuesta(claude_data)

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            import re
            match  = re.search(r'\{.*\}', raw_text, re.DOTALL)
            parsed = json.loads(match.group()) if match else {}

        resumen_text = parsed.get("resumen", raw_text)
        nivel_alerta = parsed.get("nivel_alerta", "NORMAL")
        highlights   = parsed.get("highlights", [])
        conclusion   = parsed.get("conclusion_operativa", "")

        if conclusion:
            resumen_text += f"\n\n📋 CONCLUSIÓN OPERATIVA: {conclusion}"

        relevance_score_map = {"NORMAL": 3.0, "VIGILANCIA": 6.0, "ELEVADO": 9.0}
        relevance_score     = relevance_score_map.get(nivel_alerta, 3.0)

        summary_id = make_id("summary", now.isoformat())
        supabase.table("news_summaries").upsert([{
            "id":              summary_id,
            "generated_at":    now.isoformat(),
            "period_start":    period_start.isoformat(),
            "period_end":      period_end.isoformat(),
            "summary_text":    resumen_text,
            "sources_used":    json.dumps(sources_list),
            "articles_count":  len(articles),
            "relevance_score": relevance_score,
            "created_by":      "vigia",
            "highlights":      json.dumps(highlights),
        }], on_conflict="id").execute()

        article_ids = [a.get("id") for a in articles if a.get("id")]
        if article_ids:
            for art_id in article_ids:
                supabase.table("news_raw").update({"processed": True}).eq("id", art_id).execute()

        duration = int((time.time() - start) * 1000)
        logger.info(f"📰 [FASE 2] Resumen diario generado: {len(articles)} artículos → nivel {nivel_alerta} ({duration}ms)")

    except Exception as e:
        logger.error(f"📰 [FASE 2] Error generando resumen diario: {e}")


# ═══════════════════════════════════════════
#  8. MAPA MAREOGRÁFICO - IOC API v2
# ═══════════════════════════════════════════

async def fetch_sea_level_stations_v2():
    source_id = "ioc_v2"
    start     = time.time()
    logger.info("🌊 Fetching IOC sea level stations v2 (Pacific filter)...")

    now_iso       = datetime.now(timezone.utc).isoformat()
    # Códigos verificados en la lista de estaciones de IOC (17/10/2026). Respaldo si la API v2 no devuelve alguno.
    PERU_PRIORITY = [
        {"code": "call",  "name": "Callao",              "country": "Peru", "lat": -12.07, "lon": -77.17, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "chan",  "name": "Chancay",             "country": "Peru", "lat": -11.58, "lon": -77.27, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "IsHor", "name": "Isla Hormiga, Lima",  "country": "Peru", "lat": -11.96, "lon": -77.73, "status": "online", "api_status": "Operational", "sensor_type": "prs", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "chimb", "name": "Chimbote",            "country": "Peru", "lat":  -9.08, "lon": -78.61, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "salav", "name": "Salaverry",           "country": "Peru", "lat":  -8.23, "lon": -78.98, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "lobos", "name": "Isla Lobos",          "country": "Peru", "lat":  -6.94, "lon": -80.72, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "paita", "name": "Paita",               "country": "Peru", "lat":  -5.08, "lon": -81.11, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "tala2", "name": "Talara",              "country": "Peru", "lat":  -4.58, "lon": -81.28, "status": "online", "api_status": "Operational", "sensor_type": "prs", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "pisco", "name": "Pisco",               "country": "Peru", "lat": -13.82, "lon": -76.25, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "sjuan", "name": "San Juan de Marcona", "country": "Peru", "lat": -15.36, "lon": -75.16, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "mata",  "name": "Matarani",            "country": "Peru", "lat": -17.00, "lon": -72.11, "status": "online", "api_status": "Operational", "sensor_type": "rad", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
        {"code": "ilom2", "name": "Ilo",                 "country": "Peru", "lat": -17.64, "lon": -71.35, "status": "online", "api_status": "Operational", "sensor_type": "prs", "operator": "DHN Peru", "source": "IOC-SLSMF-v2", "fetched_at": now_iso},
    ]
    peru_codes_lower = {s["code"].lower() for s in PERU_PRIORITY}

    try:
        # Lista abierta de IOC (sin clave): la API v2 exige IOC_API_KEY y respondía 401
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.get(IOC_SERVICE_URL, params={"query": "stationlist", "showall": "all", "output": "json"})
            response.raise_for_status()
            stations_raw = response.json()

        # La lista trae una fila por sensor: se queda la de lectura más reciente de cada estación
        latest = {}
        for station in stations_raw:
            code = station.get("Code")
            if code and str(station.get("lasttime") or "") >= str((latest.get(code) or {}).get("lasttime") or ""):
                latest[code] = station

        pacific_stations = []
        for code, station in latest.items():
            try:
                lat = float(station.get("Lat", 0))
                lon = float(station.get("Lon", 0))
                if not is_in_pacific(lat, lon):
                    continue

                last_time_str = str(station.get("lasttime") or "")[:19]
                is_online     = station.get("status") == 1
                if is_online:
                    try:
                        last_time = datetime.strptime(last_time_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                        is_online = last_time >= datetime.now(timezone.utc) - timedelta(hours=6)
                    except ValueError:
                        is_online = False

                pacific_stations.append({
                    "code":          code,
                    "name":          station.get("Location") or code,
                    "country":       station.get("countryname") or station.get("country") or "",
                    "lat":           lat,
                    "lon":           lon,
                    "status":        "online" if is_online else "offline",
                    "api_status":    "Operational" if station.get("status") == 1 else "Closed",
                    "last_value":    station.get("lastvalue"),
                    "last_time":     last_time_str,
                    "sensor_type":   station.get("sensor") or "",
                    "sensor_units":  station.get("units") or "",
                    "performance":   "",
                    "transmit_type": station.get("connect") or "",
                    "operator":      str(station.get("localoperator") or ""),
                    "source":        "IOC-SLSMF",
                    "fetched_at":    now_iso,
                })

            except (ValueError, TypeError, KeyError) as e:
                logger.warning(f"Skipping station: {e}")
                continue

        # Perú primero, con su estado real de la API; las que la API no devuelva quedan "offline"
        api_codes    = {s["code"].lower() for s in pacific_stations}
        peru_missing = [dict(s, status="offline") for s in PERU_PRIORITY if s["code"].lower() not in api_codes]
        pacific_stations.sort(key=lambda s: s["code"].lower() not in peru_codes_lower)
        all_stations = pacific_stations + peru_missing
        logger.info(f"🌊 Pacific: {len(pacific_stations)} (Perú sin datos en API: {len(peru_missing)}) = {len(all_stations)} total")

        if all_stations and supabase:
            supabase.table("sea_level_stations").delete().neq("code", "").execute()
            batch_size = 50
            for i in range(0, len(all_stations), batch_size):
                supabase.table("sea_level_stations").insert(all_stations[i:i+batch_size]).execute()
            logger.info(f"✅ {len(all_stations)} stations saved")

        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "success", len(pacific_stations), duration_ms=duration)
        return pacific_stations

    except httpx.HTTPStatusError as e:
        if e.response.status_code == 401:
            logger.error("❌ IOC API: 401 Unauthorized")
        else:
            logger.error(f"❌ IOC API HTTP error: {e}")
        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
        return []
    except Exception as e:
        logger.error(f"❌ Error fetching sea level stations v2: {e}")
        duration = int((time.time() - start) * 1000)
        await log_fetch(source_id, "error", error=str(e), duration_ms=duration)
        return []


async def fetch_station_sea_data(station_code: str, hours: int = 24):
    logger.info(f"🌊 Fetching tide data: station={station_code}, hours={hours}")
    now      = datetime.now(timezone.utc)
    start_dt = now - timedelta(hours=hours)

    try:
        url = "http://www.ioc-sealevelmonitoring.org/service.php"
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(url, params={
                "query":     "data",
                "code":      station_code,
                "timestart": start_dt.strftime("%Y-%m-%dT%H:%M"),
                "timestop":  now.strftime("%Y-%m-%dT%H:%M"),  # IOC ignora "timeend"
                "format":    "json"
            })
            response.raise_for_status()
            raw_data = response.json()

        processed = []
        if isinstance(raw_data, list):
            for point in raw_data:
                try:
                    val = point.get("slevel")
                    if val is not None and val != "":
                        processed.append({
                            "timestamp": point.get("stime", ""),
                            "value":     round(float(val), 4),
                            "sensor":    point.get("sensor", ""),
                        })
                except (ValueError, TypeError):
                    continue

        logger.info(f"🌊 Station {station_code}: {len(processed)} data points")
        return processed

    except Exception as e:
        logger.error(f"❌ Error fetching tide data for {station_code}: {e}")
        return []


# ═══════════════════════════════════════════
#  9. HISTORIAL MAREÓGRAFOS PERÚ - IOC (1 min)
#  Tabla sea_level_hourly: 1 fila = estación × sensor × hora UTC, values_m[1..60] = minuto 0..59
# ═══════════════════════════════════════════

IOC_SERVICE_URL = "http://www.ioc-sealevelmonitoring.org/service.php"
TIDE_SOURCE_ID  = "ioc_peru_tide"

# Código IOC → sensores que se guardan (medición del 17/10/2026). Cada sensor es su propia serie:
# la clave (estación, sensor, hora) impide duplicados y nunca se mezclan sensores con distinto cero.
PERU_TIDE_GAUGES = {
    "call":  ("rad",), "chan":  ("rad",), "chimb": ("rad",), "lobos": ("rad",), "paita": ("rad",), "salav": ("rad",),
    "pisco": ("rad",), "sjuan": ("rad",), "mata":  ("rad",), "tala2": ("prs",), "ilom2": ("prs",),
    "IsHor": ("prs",),
}


def build_sea_level_hours(station_code, sensor, raw_points):
    """Agrupa las lecturas del sensor elegido en filas horarias de 60 minutos (None = sin dato)."""
    hours = {}
    for p in raw_points:
        if p.get("sensor") != sensor or p.get("slevel") in (None, ""):
            continue
        try:
            t     = datetime.strptime(p["stime"], "%Y-%m-%d %H:%M:%S")
            value = round(float(p["slevel"]), 4)
        except (KeyError, ValueError, TypeError):
            continue
        minutes = hours.setdefault(t.replace(minute=0, second=0), [None] * 60)
        if minutes[t.minute] is None:
            minutes[t.minute] = value
    return [{"station_code": station_code,
             "sensor":       sensor,
             "hour_start":   h.strftime("%Y-%m-%dT%H:00:00Z"),
             "values_m":     v}
            for h, v in sorted(hours.items())]


async def capture_peru_sea_level(hours: int = 3):
    """Guarda las últimas `hours` horas de los mareógrafos peruanos. Idempotente: nunca sobrescribe un minuto ya guardado."""
    start  = time.time()
    now    = datetime.now(timezone.utc)
    total  = 0
    failed = []

    async with httpx.AsyncClient(timeout=60) as client:
        for code, sensors in PERU_TIDE_GAUGES.items():
            try:
                r = await client.get(IOC_SERVICE_URL, params={
                    "query":     "data",
                    "code":      code,
                    "timestart": (now - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M"),
                    "timestop":  now.strftime("%Y-%m-%dT%H:%M"),
                    "format":    "json",
                })
                r.raise_for_status()
                raw = r.json()
                if raw and isinstance(raw[0], dict) and "error" in raw[0]:
                    raise ValueError(raw[0]["error"])

                rows = [row for sensor in sensors for row in build_sea_level_hours(code, sensor, raw)]
                if rows:
                    result = supabase.rpc("upsert_sea_level_hours", {"p_rows": rows}).execute()
                    total += result.data or 0
            except Exception as e:
                logger.warning(f"Sea level {code} error: {e}")
                failed.append(code)
            await asyncio.sleep(1)  # sin ráfagas contra IOC

    duration = int((time.time() - start) * 1000)
    status   = "error" if len(failed) == len(PERU_TIDE_GAUGES) else "success"
    await log_fetch(TIDE_SOURCE_ID, status, total,
                    error=f"fallaron: {', '.join(failed)}" if failed else None, duration_ms=duration)
    logger.info(f"🌊 Mareógrafos Perú: {total} horas nuevas o completadas, {len(failed)} estaciones con error")
    await evaluar_nivel_mar(supabase)


# ═══════════════════════════════════════════
#  ORCHESTRATORS
# ═══════════════════════════════════════════

async def fetch_all():
    logger.info("═══ Starting full data fetch cycle ═══")
    await fetch_usgs()
    await fetch_ptwc()
    await fetch_ndbc_dart()
    await fetch_emsc()  # sustituye a IRIS (retirado) y chilealerta (API retirada)
    await fetch_news_rss()
    logger.info("═══ Fetch cycle complete ═══")


async def fetch_slow():
    await fetch_sea_level_stations_v2()
    try:
        supabase.rpc("refresh_sea_level_event_windows", {}).execute()
    except Exception as e:
        logger.warning(f"Event windows refresh error: {e}")


async def fetch_daily():
    await generate_daily_news_summary()


# ═══════════════════════════════════════════
#  RETENCIÓN DE fetch_log (diario del sistema)
#  Borra SOLO filas de fetch_log con más de N días. No toca ninguna tabla de datos
#  (sea_level_hourly, buoy_readings, earthquakes, tsunami_alerts, ...).
# ═══════════════════════════════════════════

FETCH_LOG_RETENTION_DAYS = 30
FETCH_LOG_MIN_RETENTION  = 7     # tope de seguridad: nunca se borra lo de los últimos 7 días


async def cleanup_fetch_log():
    days = max(FETCH_LOG_RETENTION_DAYS, FETCH_LOG_MIN_RETENTION)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        # primero se cuentan (solo el total, sin traer filas) para dejar constancia en el log
        old =(supabase.table("fetch_log").select("id", count="exact")
               .lt("fetched_at", cutoff).limit(1).execute())
        total = old.count or 0
        if total == 0:
            logger.info(f"🧹 fetch_log: nada que borrar (retención {days} días)")
            return
        supabase.table("fetch_log").delete().lt("fetched_at", cutoff).execute()
        logger.info(f"🧹 fetch_log: {total} registros de más de {days} días borrados")
    except Exception as e:
        logger.warning(f"fetch_log cleanup error (no fatal): {e}")


# ═══════════════════════════════════════════
#  FASTAPI APP
# ═══════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    global supabase
    supabase = create_client(SUPABASE_URL, SUPABASE_KEY)
    app.state.supabase = supabase     # para olas_estimacion.py
    logger.info("Supabase connected")

    await load_jwks()

    try:
        await fetch_all()
    except Exception as e:
        logger.error(f"⚠️ Initial fetch_all failed (non-fatal): {e}")

    try:
        await fetch_slow()
    except Exception as e:
        logger.error(f"⚠️ Initial fetch_slow failed (non-fatal): {e}")

    scheduler.add_job(fetch_all,   "interval", minutes=5,  id="fetch_all")
    scheduler.add_job(fetch_slow,  "interval", minutes=30, id="fetch_slow")
    scheduler.add_job(fetch_daily, "cron", hour=6, minute=0, id="fetch_daily")
    scheduler.add_job(fetch_telegram_igp, "interval", minutes=5, id="telegram_igp", args=[supabase])
    scheduler.add_job(fetch_igp_web, "interval", minutes=5, id="igp_web", args=[supabase])
    scheduler.add_job(capture_peru_sea_level, "interval", minutes=5, id="sea_level_peru")
    scheduler.add_job(capture_peru_sea_level, "cron", hour=6, minute=30, id="sea_level_peru_48h", kwargs={"hours": 48})
    scheduler.add_job(cleanup_fetch_log, "cron", hour=3, minute=15, id="fetch_log_retention")
    en_un_minuto = datetime.now(timezone.utc) + timedelta(minutes=1)
    scheduler.add_job(fetch_dhn_avisos, "interval", minutes=30, id="dhn_avisos", args=[supabase, log_fetch], next_run_time=en_un_minuto)
    scheduler.add_job(fetch_waves,      "interval", hours=6,    id="ww3_olas",   args=[supabase, log_fetch], next_run_time=en_un_minuto)
    scheduler.add_job(fetch_pacifico,   "interval", minutes=10, id="pacifico",   args=[supabase, log_fetch, build_earthquake_record, is_in_pacific], next_run_time=en_un_minuto)
    scheduler.add_job(actualizar_estimacion, "interval", hours=1, id="olas_estimacion", args=[supabase], max_instances=1, coalesce=True, next_run_time=en_un_minuto + timedelta(minutes=2))
    scheduler.add_job(actualizar_medida, "interval", minutes=10, id="olas_medida", args=[supabase], max_instances=1, coalesce=True, next_run_time=en_un_minuto + timedelta(minutes=1))
    scheduler.add_job(actualizar_salida, "interval", minutes=15, id="olas_salida", args=[supabase], max_instances=1, coalesce=True, next_run_time=en_un_minuto + timedelta(minutes=17))
    scheduler.add_job(barrer_noticias, "interval", hours=12, id="noticias_desbordes", args=[supabase], max_instances=1, coalesce=True, next_run_time=en_un_minuto + timedelta(minutes=5))
    if telegram_activo():
        scheduler.add_job(ciclo_telegram, "interval", minutes=1, id="telegram_avisos", args=[supabase], max_instances=1, coalesce=True,
                          next_run_time=datetime.now(timezone.utc) + timedelta(seconds=90))
        logger.info("📱 Avisos por Telegram: encendidos")
    scheduler.start()
    logger.info("Scheduler: fetch/5min | sea_level/30min | mareografos_peru/5min (+48h a 06:30UTC) | resumen_diario/06:00UTC")

    # [FASE 3] IGP Twitter Filtered Stream — arranque correcto dentro del event loop
    asyncio.create_task(start_igp_stream(supabase))
    logger.info("🐦 IGP Filtered Stream: iniciado")
    asyncio.create_task(fetch_telegram_igp(supabase))
    logger.info("📡 Telegram IGP: scraper iniciado (@sismos_peru_igp)")
    asyncio.create_task(fetch_igp_web(supabase))
    logger.info("🌐 IGP Web scraper iniciado (ultimosismo.igp.gob.pe)")
    ref_task = asyncio.create_task(backfill_reference(supabase, PERU_TIDE_GAUGES))  # se guarda la referencia para que no se recoja a medias

    yield

    scheduler.shutdown()
    logger.info("Scheduler stopped")


app = FastAPI(
    title="CNAT - Sistema de Alerta Temprana de Tsunamis",
    description="Backend de ingesta de datos -- DHN Marina de Guerra del Perú | MICROHELP © 2026",
    version="2.11.0",  # [FASE 3] IGP Twitter Stream
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "https://cnat-frontend.vercel.app",
        "https://cnat-frontend-git-main-juliomarchenas-projects.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ═══════════════════════════════════════════
#  ENDPOINTS
# ═══════════════════════════════════════════

app.include_router(olas_router)


@app.get("/")
async def root():
    return {
        "system":   "CNAT - Centro Nacional de Alerta de Tsunamis",
        "provider": "MICROHELP",
        "status":   "operational",
        "version":  "2.11.0",
        "phase":    "FASE 3 - IGP Twitter Stream",
    }


@app.get("/health")
async def health():
    try:
        result = supabase.table("sources").select("id", count="exact").execute()
        return {
            "status":        "healthy",
            "sources_count": result.count,
            "timestamp":     datetime.now(timezone.utc).isoformat()
        }
    except Exception as e:
        return {"status": "unhealthy", "error": str(e)}


@app.get("/fetch")
async def trigger_fetch(user: dict = Depends(get_current_user)):
    await fetch_all()
    return {"status": "fetch completed", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/fetch-summary")
async def trigger_summary(user: dict = Depends(get_current_user)):
    await generate_daily_news_summary()
    return {"status": "summary generated", "timestamp": datetime.now(timezone.utc).isoformat()}


@app.get("/api/sources")
async def get_sources(user: dict = Depends(get_current_user)):
    result = supabase.table("sources").select("*").order("source_type").execute()
    return result.data


@app.get("/api/earthquakes")
async def get_earthquakes(limit: int = 50, min_mag: float = 0, user: dict = Depends(get_current_user)):
    result = (supabase.table("earthquakes")
              .select("*")
              .gte("magnitude", min_mag)
              .order("event_time", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/earthquakes/local")
async def get_local_earthquakes(limit: int = 50, user: dict = Depends(get_current_user)):
    result = (supabase.table("earthquakes")
              .select("*")
              .eq("is_local", True)
              .order("event_time", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/earthquakes/by-dhn-level/{level}")
async def get_earthquakes_by_dhn_level(level: str, limit: int = 50, user: dict = Depends(get_current_user)):
    level_upper  = level.upper()
    valid_levels = {"INFORMACION", "ALERTA", "ALARMA", "NO_APLICA"}
    if level_upper not in valid_levels:
        return {"error": f"Nivel invalido. Validos: {', '.join(sorted(valid_levels))}"}
    result = (supabase.table("earthquakes")
              .select("*")
              .eq("dhn_level", level_upper)
              .order("event_time", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/alerts")
async def get_alerts(limit: int = 20, user: dict = Depends(get_current_user)):
    result = (supabase.table("tsunami_alerts")
              .select("*")
              .order("issued_at", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/buoys")
async def get_buoys(user: dict = Depends(get_current_user)):
    result = supabase.table("buoy_stations").select("*").execute()
    return result.data


@app.get("/api/buoy-readings/{station_id}")
async def get_buoy_readings(station_id: str, limit: int = 100, user: dict = Depends(get_current_user)):
    result = (supabase.table("buoy_readings")
              .select("*")
              .eq("station_id", station_id)
              .order("reading_time", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/thresholds")
async def get_thresholds(user: dict = Depends(get_current_user)):
    result = supabase.table("alert_thresholds").select("*").order("priority").execute()
    return result.data


@app.get("/api/news")
async def get_news(limit: int = 20, user: dict = Depends(get_current_user)):
    result = (supabase.table("news")
              .select("*")
              .order("published_at", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/news/raw")
async def get_news_raw(limit: int = 50, source_id: str = None, user: dict = Depends(get_current_user)):
    query = supabase.table("news_raw").select("*").order("fetched_at", desc=True).limit(limit)
    if source_id:
        query = query.eq("source_id", source_id)
    result = query.execute()
    return result.data


@app.get("/api/news/summary")
async def get_news_summary(limit: int = 5, user: dict = Depends(get_current_user)):
    result = (supabase.table("news_summaries")
              .select("*")
              .order("generated_at", desc=True)
              .limit(limit)
              .execute())
    return result.data


@app.get("/api/news/summary/latest")
async def get_latest_summary(user: dict = Depends(get_current_user)):
    result = (supabase.table("news_summaries")
              .select("*")
              .order("generated_at", desc=True)
              .limit(1)
              .execute())
    if result.data:
        return result.data[0]
    return {"message": "No hay resúmenes disponibles aún. Ejecuta /fetch-summary para generar el primero."}


@app.get("/api/fetch-log")
async def get_fetch_log(limit: int = 50, user: dict = Depends(get_current_user)):
    result = (supabase.table("fetch_log")
              .select("*")
              .order("fetched_at", desc=True)
              .limit(limit)
              .execute())
    return result.data


# ─── [FASE 3] IGP Tweets ───
@app.get("/api/igp-tweets")
async def get_igp_tweets(limit: int = 10, user: dict = Depends(get_current_user)):
    """[FASE 3] Últimos tweets del IGP @Sismos_Peru_IGP"""
    try:
        result = (supabase.table("igp_tweets")
                  .select("*")
                  .order("published_at", desc=True)
                  .limit(limit)
                  .execute())
        return result.data
    except Exception as e:
        logger.error(f"igp_tweets error: {e}")
        return []


# ═══════════════════════════════════════════
#  ENDPOINTS: MAPA MAREOGRÁFICO
# ═══════════════════════════════════════════

@app.get("/api/sealevel/stations")
async def get_sealevel_stations(user: dict = Depends(get_current_user)):
    try:
        result = supabase.table("sea_level_stations").select("*").execute()
        return {"stations": result.data, "count": len(result.data), "source": "IOC-SLSMF-v2"}
    except Exception as e:
        logger.warning(f"sea_level_stations query error: {e}")
        return {"stations": [], "count": 0, "source": "IOC-SLSMF-v2"}


@app.get("/api/sealevel/station/{code}")
async def get_station_data(code: str, hours: int = 24, user: dict = Depends(get_current_user)):
    data = await fetch_station_sea_data(code, hours)
    if data:
        values = [p["value"] for p in data]
        stats  = {
            "min":    round(min(values), 3),
            "max":    round(max(values), 3),
            "mean":   round(sum(values) / len(values), 3),
            "range":  round(max(values) - min(values), 3),
            "points": len(data),
        }
    else:
        stats = {}
    return {"code": code, "data": data, "stats": stats}


@app.get("/api/sealevel/station/{code}/metadata")
async def get_station_metadata(code: str, user: dict = Depends(get_current_user)):
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(f"{IOC_V2_BASE}/stations/{code}", headers=get_ioc_headers())
            response.raise_for_status()
            data = response.json()
        if isinstance(data, list) and len(data) > 0:
            return {"code": code, "metadata": data[0]}
        return {"code": code, "metadata": data}
    except Exception as e:
        logger.error(f"Metadata error for {code}: {e}")
        return {"code": code, "error": str(e)}


@app.get("/api/telegram-igp")
async def trigger_telegram_igp(user: dict = Depends(get_current_user)):
    """[FASE 3.1] Dispara manualmente el scraper de Telegram IGP"""
    count = await fetch_telegram_igp(supabase)
    return {"status": "ok", "new_messages": count, "timestamp": datetime.now(timezone.utc).isoformat()}

@app.get("/api/dashboard")
async def get_dashboard(user: dict = Depends(get_current_user)):
    """Consolidated endpoint for the frontend dashboard"""
    # Se piden más de 500 porque el mismo sismo puede venir de varias agencias: queda uno solo por sismo
    earthquakes = sin_duplicados((supabase.table("earthquakes")
                   .select("*").order("event_time", desc=True).limit(900).execute()).data)[:500]

    # Boletines de tsunami: los 10 últimos, más todo aviso vigente aunque ya haya boletines posteriores
    alerts = marcar_vigentes((supabase.table("tsunami_alerts")
              .select("*").order("issued_at", desc=True).limit(100).execute()).data)
    alerts = [a for i, a in enumerate(alerts) if i < 10 or a["vigente"]]
    alerts.sort(key=lambda a: not a["vigente"])     # primero los vigentes; dentro de cada grupo, el más reciente

    buoys   = supabase.table("buoy_stations").select("*").execute().data
    sources = supabase.table("sources").select("*").execute().data

    thresholds = supabase.table("alert_thresholds").select("*").order("priority").execute().data

    news = (supabase.table("news")
            .select("*").order("published_at", desc=True).limit(10).execute()).data

    # [FASE 2] Último resumen diario para ARIA/VIGÍA
    try:
        summary_result = (supabase.table("news_summaries")
                          .select("id,generated_at,summary_text,relevance_score,articles_count,highlights,created_by")
                          .order("generated_at", desc=True).limit(1).execute())
        latest_summary = summary_result.data[0] if summary_result.data else None
    except Exception:
        latest_summary = None

    # [FASE 3] Últimos tweets del IGP
    try:
        igp_tweets = (supabase.table("igp_tweets")
                      .select("*")
                      .order("published_at", desc=True)
                      .limit(5)
                      .execute()).data
    except Exception:
        igp_tweets = []

    # [IGP] Reportes de los últimos 7 días, para la lista de sismos y el mapa
    try:
        desde_igp  = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        igp_semana = (supabase.table("igp_tweets")
                      .select("id,published_at,magnitude,depth_km,latitude,longitude,lugar,raw_text")
                      .gte("published_at", desde_igp)
                      .order("published_at", desc=True).limit(200).execute()).data
    except Exception as e:
        logger.error(f"IGP de la semana error: {e!r}")
        igp_semana = igp_tweets

    # [MAR] Nivel del mar por puerto, alertas, aviso vigente de la DHN y olas
    try:
        mar = await asyncio.to_thread(resumen_mar, supabase)
    except Exception as e:
        logger.error(f"Resumen del mar error: {e!r}")
        mar = None

    try:
        sl_stations = supabase.table("sea_level_stations").select("code,status", count="exact").execute()
        sl_count    = sl_stations.count or 0
        sl_online   = sum(1 for s in (sl_stations.data or []) if s.get("status") == "online")
    except Exception:
        sl_count = 0
        sl_online = 0

    # Todo lo "activo" (riesgo, alertas, críticos) considera solo las últimas 48 h; total_earthquakes y local_count siguen siendo de los 500 últimos
    risk_cutoff = datetime.now(timezone.utc) - timedelta(hours=48)

    def _reciente(e, campo="event_time"):
        try:
            return datetime.fromisoformat(str(e.get(campo)).replace("Z", "+00:00")) >= risk_cutoff
        except ValueError:
            return False

    recent_eq     = [e for e in earthquakes if _reciente(e)]
    recent_alerts = [a for a in alerts if a["vigente"]]   # un boletín informativo no es una alerta

    critical_count = sum(1 for e in recent_eq if e.get("severity") == "critical")
    warning_count  = sum(1 for e in recent_eq if e.get("severity") == "warning")
    alert_buoys    = sum(1 for b in buoys if b.get("status") in ("alert", "warning"))
    for s in sources:
        s["en_linea"] = fuente_en_linea(s)                # trae datos dentro de su propio ritmo
    sources_online = sum(1 for s in sources if s["en_linea"])
    live_sources   = [s for s in sources if s.get("status") != "inactive"]  # status inactive = fuente retirada a propósito no es un error

    # Boya DART en línea = última lectura con menos de 8 h (en modo normal la DART transmite cada 6 h)
    online_cutoff = datetime.now(timezone.utc) - timedelta(hours=8)
    dart_buoys    = [b for b in buoys if b.get("source_id") == "ndbc"]
    for b in dart_buoys:
        try:
            last = (supabase.table("buoy_readings").select("reading_time")
                    .eq("station_id", b["id"]).order("reading_time", desc=True).limit(1).execute()).data
        except Exception:
            last = []
        b["last_reading_at"] = last[0]["reading_time"] if last else None
        b["online"]          = bool(last) and datetime.fromisoformat(last[0]["reading_time"]) >= online_cutoff
    online_buoys = sum(1 for b in dart_buoys if b["online"])

    dhn_alarma_count      = sum(1 for e in recent_eq if e.get("dhn_level") == "ALARMA")
    dhn_alerta_count      = sum(1 for e in recent_eq if e.get("dhn_level") == "ALERTA")
    dhn_informacion_count = sum(1 for e in recent_eq if e.get("dhn_level") == "INFORMACION")
    local_count           = sum(1 for e in earthquakes if e.get("is_local") is True)
    risk_local            = sum(1 for e in recent_eq if e.get("is_local") is True)

    if dhn_alarma_count > 0:
        risk_level = "ALTO"
    elif dhn_alerta_count > 0:
        risk_level = "MEDIO"
    elif risk_local > 0:
        risk_level = "BAJO-VIGILANCIA"
    else:
        risk_level = "BAJO"

    return {
        "kpis": {
            "total_earthquakes":       len(earthquakes),
            "critical_count":          critical_count,
            "warning_count":           warning_count,
            "active_alerts":           len(recent_alerts),
            "alert_buoys":             alert_buoys,
            "total_buoys":             len(buoys),
            "online_buoys":            online_buoys,
            "total_dart_buoys":        len(dart_buoys),
            "sources_online":          sources_online,
            "total_sources":           len(live_sources),
            "sealevel_stations":       sl_count,
            "sealevel_online":         sl_online,
            "risk_level":              risk_level,
            "dhn_alarma_count":        dhn_alarma_count,
            "dhn_alerta_count":        dhn_alerta_count,
            "dhn_informacion_count":   dhn_informacion_count,
            "local_earthquakes_count": local_count,
        },
        "earthquakes":  earthquakes,
        "igp_semana":   igp_semana,
        "alerts":       alerts,
        "buoys":        buoys,
        "sources":      sources,
        "thresholds":   thresholds,
        "news":         news,
        "news_summary": latest_summary,
        "igp_tweets":   igp_tweets,        # [FASE 3]
        "mar":          mar,               # [MAR v1.1]
        "last_update":  datetime.now(timezone.utc).isoformat(),
    }
