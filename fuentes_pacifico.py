"""
fuentes_pacifico.py — v1.1
CNAT - Centro Nacional de Alerta de Tsunamis
Fuentes oficiales de otros países del Pacífico
MICROHELP © 2026

Sismos:   Japón (JMA), Indonesia (BMKG) y Australia (Geoscience Australia)
Tsunamis: Japón (JMA), Ecuador (INOCAR) y Colombia (DIMAR)

- Cada fuente se lee por separado: si una falla queda en ERROR y las demás siguen.
- Los identificadores son estables: volver a leer no duplica.
- El mismo sismo llega por varias agencias: `sin_duplicados` deja uno solo.
- IGEPN (Ecuador) y SNAM (Chile) piden comprobar que el visitante es humano y Rusia no entrega
  sus datos fuera de su página: quedan fuera. Un sismo automático del IGEPN llegó a figurar como
  M7.5 en Ica (20/11/2026) cuando fue M6.7 en Junín, así que tampoco se toma de INOCAR.
"""

import re
import time
import json
import asyncio
import logging
import math
from datetime import datetime, timedelta, timezone

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("cnat.pacifico")

HEADERS  = {"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)", "Accept-Language": "es,en;q=0.8"}
JMA      = "https://www.jma.go.jp/bosai"
BMKG_URL = "https://data.bmkg.go.id/DataMKG/TEWS/gempaterkini.json"
GA_URL   = "https://earthquakes.ga.gov.au/geoserver/earthquakes/wfs"
INOCAR   = "https://www.inocar.mil.ec/tsunamis/"
DIMAR    = "https://www.dimar.mil.co/tsunami"

MAG_MINIMA        = 4.0
MAG_BOLETIN       = 5.5    # un boletín solo informativo se guarda desde esta magnitud
DIAS_SISMOS       = 7
DIAS_BOLETINES    = 30
HORA_CONTINENTAL  = timezone(timedelta(hours=-5))   # Ecuador y Colombia


# ═══════════════════════════════════════════
#  REGLAS COMUNES
# ═══════════════════════════════════════════

PRIORIDAD = {"usgs": 0, "emsc": 1, "jma_sismo": 2, "bmkg": 3, "ga": 4}


def _t(v):
    return datetime.fromisoformat(str(v).replace("Z", "+00:00"))


def _km(a, b):
    p1, p2 = math.radians(float(a["latitude"])), math.radians(float(b["latitude"]))
    dl = math.radians(float(a["longitude"]) - float(b["longitude"]))
    h  = math.sin((p1 - p2) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


def mismo_sismo(a, b, ta=None, tb=None):
    """Mismo sismo visto por dos agencias. JMA redondea la hora al minuto: por eso 60 s más ese margen (90 s).
    Si las magnitudes difieren mucho no se unen: un sismo grande nunca se oculta detrás de uno pequeño."""
    return (a["source_id"] != b["source_id"]
            and abs(((ta or _t(a["event_time"])) - (tb or _t(b["event_time"]))).total_seconds()) <= 90
            and abs(float(a["magnitude"]) - float(b["magnitude"])) <= 1.2
            and _km(a, b) <= 150)


def sin_duplicados(sismos):
    """Deja un solo registro por sismo: USGS, luego EMSC, luego las demás. Conserva el orden de entrada."""
    quedan, por_minuto = set(), {}
    for i in sorted(range(len(sismos)), key=lambda i: (PRIORIDAD.get(sismos[i].get("source_id"), 9), i)):
        e = sismos[i]
        try:
            t = _t(e["event_time"])
            m = int(t.timestamp() // 60)
            if any(mismo_sismo(e, o, t, to) for d in (-2, -1, 0, 1, 2) for o, to in por_minuto.get(m + d, ())):
                continue
            por_minuto.setdefault(m, []).append((e, t))
        except (KeyError, ValueError, TypeError):
            pass                       # dato incompleto: se conserva tal cual
        quedan.add(i)
    return [e for i, e in enumerate(sismos) if i in quedan]


def _raw(a):
    r = a.get("raw_data")
    if isinstance(r, str):
        try:
            r = json.loads(r)
        except ValueError:
            r = None
    r = r if isinstance(r, dict) else {}
    if a.get("source_id") == "ptwc" and not r.get("evento"):
        # La NOAA solo dice a qué evento pertenece un boletín en su enlace: .../events/PHEB/2026/06/07/26158002/3/...
        m = re.search(r"/events/(\w+/\d{4}/\d\d/\d\d/\w+)/(\d+)/", " ".join(map(str, r.get("links") or [])) + " " + (a.get("message") or ""))
        if m:
            r = {**r, "evento": m[1], "n": int(m[2])}
    return r


def marcar_vigentes(alertas, ahora=None, horas=48):
    """vigente=True: aviso no informativo de las últimas `horas` que ningún boletín posterior del mismo evento cambió."""
    corte, ultimo = (ahora or datetime.now(timezone.utc)) - timedelta(hours=horas), {}

    def clave(a):
        return a.get("source_id"), _raw(a).get("evento") or a.get("id")

    def orden(a):
        return _t(a["issued_at"]), _raw(a).get("n") or 0

    for a in alertas:
        k = clave(a)
        if k not in ultimo or orden(a) > orden(ultimo[k]):
            ultimo[k] = a
    for a in alertas:
        a["vigente"] = (a.get("alert_type") in ("ALARMA", "ALERTA") and _t(a["issued_at"]) >= corte
                        and ultimo[clave(a)] is a)
    return alertas


def clasificar_boletin_noaa(titulo, resumen):
    """El título del PTWC/NTWC es solo el lugar: el nivel viene en 'Category'. → (severity, alert_type)"""
    m     = re.search(r"Category:\s*</strong>\s*([^<]+)", resumen or "", re.I)
    nivel = f"{m.group(1) if m else ''} {titulo or ''}".upper()
    if re.search(r"CANCEL|FINAL|TEST", nivel):
        return "info", "INFORMACION"
    if "WARNING" in nivel or "ALARMA" in nivel:
        return "critical", "ALARMA"
    if re.search(r"WATCH|ADVISORY|THREAT|ALERTA", nivel):
        return "warning", "ALERTA"
    return "info", "INFORMACION"


def fuente_en_linea(s, ahora=None):
    """Trae datos de verdad: activa y leída dentro de su propio ritmo (2,5 veces su intervalo; mínimo 15 minutos)."""
    if s.get("status") != "active" or s.get("fetch_mode") in (None, "pending") or not s.get("last_fetch"):
        return False
    limite = max(900, 2.5 * (s.get("fetch_interval_seconds") or 300))
    return ((ahora or datetime.now(timezone.utc)) - _t(s["last_fetch"])).total_seconds() <= limite


def marcar_fuente(supabase, source_id, ok=True):
    """Actualiza el letrero de una fuente. Nunca interrumpe a quien la llama."""
    try:
        supabase.table("sources").update({
            "status": "active" if ok else "error", "last_fetch": datetime.now(timezone.utc).isoformat(),
        }).eq("id", source_id).execute()
    except Exception as e:
        logger.warning(f"No se pudo actualizar la fuente {source_id}: {e!r}")


# ═══════════════════════════════════════════
#  JAPÓN (JMA)
# ═══════════════════════════════════════════

def _coord_jma(cod):
    """'+43.7+147.0-40000/' o, en grados y minutos, '+4341.3+14658.7-52000/' → (lat, lon, prof_km)"""
    m = re.match(r"([+-])(\d+(?:\.\d+)?)([+-])(\d+(?:\.\d+)?)(?:([+-]\d+))?", cod or "")
    if not m:
        return None

    def grados(signo, txt):
        v = float(txt)
        if len(txt.split(".")[0]) >= 4:
            v = v // 100 + (v % 100) / 60
        return -v if signo == "-" else v
    return round(grados(m[1], m[2]), 3), round(grados(m[3], m[4]), 3), abs(int(m[5])) / 1000 if m[5] else 0


RUMBO = {"north": "norte", "south": "sur", "east": "este", "west": "oeste",
         "northeast": "noreste", "northwest": "noroeste", "southeast": "sureste", "southwest": "suroeste"}
OTROS_JMA = {"Aleutian Islands": "Islas Aleutianas", "Kuril Islands": "Islas Kuriles", "Taiwan": "Taiwán"}


def lugar_jma(en, lat, lon, lejano=False):
    s = re.sub(r"\s+", " ", re.sub(r"[\u200b-\u200d\ufeff]", "", en or "")).strip()
    s = re.sub(r"\s*-\s+", "-", s)
    s = re.sub(r"(\w+) Prefecture\b", r"\1", s)
    m = re.match(r"(?:Off )?the (\w+) Coast of (?:the )?(.+)", s, re.I) if s.lower().startswith("off") else None
    if m and m[1].lower() in RUMBO:
        s = f"Frente a la costa {RUMBO[m[1].lower()]} de {m[2]}"
    elif re.match(r"Off the Coast of ", s, re.I):
        s = "Frente a la costa de " + s[17:]
    elif re.match(r"Adjacent Sea of ", s, re.I):
        s = "Mar cercano a " + s[16:]
    elif re.match(r"Adjacent ", s, re.I):
        s = "Cerca de " + s[9:]
    s = OTROS_JMA.get(s, s).replace("Kamchatka Peninsula", "península de Kamchatka, Rusia")
    s = re.sub(r"\b(?:the )?(\w+) Peninsula", r"la península de \1", s, flags=re.I)
    s = re.sub(r"\b([\w-]+) Islands?\b(?! Region)", r"\1", s) if "Okinawa Main" not in s else s.replace("Okinawa Main Island", "Okinawa")
    enjapon = not lejano and 20 <= lat <= 46.5 and 122 <= lon <= 149 and "Rusia" not in s and "Taiwán" not in s
    return s + (", Japón" if enjapon else "")


def parse_jma_sismos(lista, desde):
    """Un registro por sismo (eid), con el informe más reciente que trae magnitud y coordenadas."""
    vistos = {}
    for x in sorted(lista, key=lambda x: str(x.get("rdt") or ""), reverse=True):
        eid, c = x.get("eid"), _coord_jma(x.get("cod"))
        if not eid or eid in vistos or not c or x.get("ift") == "取消":
            continue
        try:
            mag, t = float(x.get("mag")), _t(x["at"]).astimezone(timezone.utc)
        except (TypeError, ValueError, KeyError):
            continue                    # magnitud desconocida ("Ｍ不明")
        vistos[eid] = None
        if mag < MAG_MINIMA or t < desde:
            continue
        vistos[eid] = dict(eq_id=f"jma{eid}", source_id="jma_sismo", magnitude=mag, depth_km=c[2], latitude=c[0], longitude=c[1],
                           place=lugar_jma(x.get("en_anm") or x.get("anm"), c[0], c[1], lejano="遠地" in (x.get("ttl") or "")),
                           event_time=t.isoformat())
    return [v for v in vistos.values() if v]


def nivel_jma(kinds, ift=None):
    """Tipos por tramo de costa → (severity, alert_type, texto)"""
    # Una cancelación (解除) o un aviso anulado (取消) ya no cuenta como alerta
    vivos = [k for k in kinds if k and "解除" not in k and "なし" not in k] if ift != "取消" else []
    if any("大津波警報" in k for k in vivos):
        return "critical", "ALARMA", "Alarma de gran tsunami"
    if any("津波警報" in k for k in vivos):
        return "critical", "ALARMA", "Alarma de tsunami"
    if any("津波注意報" in k for k in vivos):
        return "warning", "ALERTA", "Advertencia de tsunami"
    if any("予報" in k for k in vivos):
        return "info", "INFORMACION", "Cambios leves del nivel del mar, sin peligro"
    return "info", "INFORMACION", "Aviso cancelado o sin riesgo de tsunami"


def parse_jma_tsunami(lista, desde):
    filas = []
    for x in lista:
        try:
            emitido = _t(x["rdt"]).astimezone(timezone.utc)
        except (KeyError, ValueError):
            continue
        if emitido < desde:
            continue
        sev, tipo, texto = nivel_jma([k.get("kind") or "" for k in x.get("kind") or []], x.get("ift"))
        c     = _coord_jma(x.get("cod")) or (0, 0, 0)
        lugar = lugar_jma(x.get("en_anm") or x.get("anm"), c[0], c[1], lejano=not (20 <= c[0] <= 46.5 and 122 <= c[1] <= 149))
        filas.append({
            "id": f"jma-t-{x.get('eid')}-{x.get('ctt')}", "source_id": "jma_tsunami", "alert_type": tipo, "severity": sev,
            "title":     f"Japón (JMA): {texto}. Sismo M{x.get('mag') or '?'}, {lugar}"[:500],
            "message":   f"Aviso para {len(x.get('kind') or [])} tramos de la costa de Japón.",
            "issued_at": emitido.isoformat(),
            "raw_data":  {"evento": x.get("eid"), "n": int(re.sub(r"\D", "", str(x.get("ser") or "")) or 0), "links": [f"{JMA}/tsunami/data/{x.get('json')}"]},
        })
    return filas


# ═══════════════════════════════════════════
#  INDONESIA (BMKG)
# ═══════════════════════════════════════════

RUMBO_ID = {"Utara": "N", "Selatan": "S", "Timur": "E", "Barat": "O", "TimurLaut": "NE", "BaratLaut": "NO", "Tenggara": "SE", "BaratDaya": "SO"}
ZONA_ID  = {"SULUT": "Célebes Septentrional", "SULTENG": "Célebes Central", "SULSEL": "Célebes Meridional", "SULTRA": "Célebes Suroriental",
            "SULBAR": "Célebes Occidental", "NTT": "Nusa Tenggara Oriental", "NTB": "Nusa Tenggara Occidental", "JATIM": "Java Oriental",
            "JATENG": "Java Central", "JABAR": "Java Occidental", "SUMUT": "Sumatra Septentrional", "SUMBAR": "Sumatra Occidental",
            "SUMSEL": "Sumatra Meridional", "MALUT": "Molucas Septentrionales", "MALUKU": "Molucas", "PAPUABRT": "Papúa Occidental"}


def lugar_bmkg(s):
    m = re.match(r"(\d+)\s*km\s+(\w+)\s+(.+)", (s or "").strip())
    if not m:
        return f"{(s or '').strip().title()}, Indonesia".lstrip(", ")
    partes = [ZONA_ID.get(p.strip().upper(), p.strip().title()) for p in m[3].split("-")]
    return f"{m[1]} km al {RUMBO_ID.get(m[2], m[2])} de {', '.join(partes)}, Indonesia"


def parse_bmkg(datos, desde):
    lista = ((datos or {}).get("Infogempa") or {}).get("gempa") or []
    if not lista:
        raise ValueError("BMKG no devolvió sismos")
    filas = []
    for x in lista:
        try:
            t        = _t(x["DateTime"]).astimezone(timezone.utc)
            lat, lon = (float(v) for v in x["Coordinates"].split(","))
            mag      = float(x["Magnitude"])
            prof     = float(re.search(r"[\d.]+", x["Kedalaman"])[0])
        except (KeyError, ValueError, TypeError):
            continue
        if mag < MAG_MINIMA or t < desde:
            continue
        pot = (x.get("Potensi") or "").lower()
        filas.append(dict(eq_id=f"bmkg{t:%Y%m%d%H%M%S}", source_id="bmkg", magnitude=mag, depth_km=prof, latitude=lat, longitude=lon,
                          place=lugar_bmkg(x.get("Wilayah")), event_time=t.isoformat(),
                          tsunami_flag=int("berpotensi tsunami" in pot and "tidak" not in pot)))
    return filas


# ═══════════════════════════════════════════
#  AUSTRALIA (Geoscience Australia)
# ═══════════════════════════════════════════

ESTADOS_AU = {"WA", "NT", "SA", "QLD", "NSW", "VIC", "TAS", "ACT"}


def parse_ga(datos, desde, en_pacifico):
    lista = (datos or {}).get("features") or []
    if not lista:
        raise ValueError("Geoscience Australia no devolvió sismos")
    filas = []
    for f in lista:
        p = f.get("properties") or {}
        try:
            t        = _t(p["origin_time"])
            lon, lat = (float(v) for v in f["geometry"]["coordinates"][:2])
            mag      = float(p["preferred_magnitude"])
        except (KeyError, ValueError, TypeError):
            continue
        # La lista trae filas de prueba sin identificador y con fecha del año 2100
        if not p.get("event_id") or t > datetime.now(timezone.utc) + timedelta(minutes=10) or t < desde:
            continue
        if round(mag, 1) < MAG_MINIMA or not en_pacifico(lat, lon):
            continue
        lugar = p.get("description") or ""
        if p.get("located_in_australia") == "Y" or lugar.split(",")[-1].strip() in ESTADOS_AU:
            lugar += ", Australia"
        filas.append(dict(eq_id=p["event_id"], source_id="ga", magnitude=mag, depth_km=float(p.get("depth") or 0),
                          latitude=lat, longitude=lon, place=lugar, event_time=t.isoformat()))
    return filas


# ═══════════════════════════════════════════
#  ECUADOR (INOCAR) Y COLOMBIA (DIMAR)
# ═══════════════════════════════════════════

def nivel_boletin(texto):
    """Nombre del boletín en español → (severity, alert_type)"""
    s = (texto or "").lower()
    if "cancelaci" in s or "finaliz" in s:
        return "info", "INFORMACION"
    if "alerta" in s or "alarma" in s:
        return "critical", "ALARMA"
    if any(p in s for p in ("observaci", "vigilancia", "advertencia")):
        return "warning", "ALERTA"
    return "info", "INFORMACION"


def _limpio(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def parse_inocar(html, desde):
    soup, filas, leidas = BeautifulSoup(html, "lxml"), [], 0
    for tr in soup.select("table tr"):
        c = tr.find_all("td")
        if len(c) < 6:
            continue
        datos = dict(re.findall(r"(Lat|Lon|M|Prof):\s*(-?[\d.]+)", c[2].get("title") or ""))
        bols  = re.findall(r"\[(\d{4}-\d\d-\d\d \d\d:\d\d)\]\s*([^\[#]+?)\s*#(\d+)", _limpio(c[4].get_text(" ")))
        ref   = re.search(r"idef=([^&]+)", (c[5].find("a") or {}).get("href", "") if c[5].find("a") else "")
        if not bols or not ref:
            continue
        leidas += 1
        try:
            mag, lat, lon = float(datos["M"]), float(datos["Lat"]), float(datos["Lon"])
        except (KeyError, ValueError):
            continue
        hay_aviso = any(nivel_boletin(b[1])[1] != "INFORMACION" for b in bols)
        # El cálculo automático del IGEPN lejos de Ecuador no es confiable: solo cuenta si hubo un aviso
        lejos = ref[1].startswith("igepn") and not (-5.5 <= lat <= 4 and -92 <= lon <= -75)
        if not hay_aviso and (mag < MAG_BOLETIN or lejos):
            continue
        for hora, nombre, n in bols:
            emitido = datetime.strptime(hora, "%Y-%m-%d %H:%M").replace(tzinfo=HORA_CONTINENTAL).astimezone(timezone.utc)
            if emitido < desde:
                continue
            nombre = _limpio(nombre).replace("Boletin", "Boletín")
            sev, tipo = nivel_boletin(nombre)
            filas.append({
                "id": f"inocar-{ref[1]}-{n}", "source_id": "inocar", "alert_type": tipo, "severity": sev,
                "title":     f"Ecuador (INOCAR): {nombre} n.º {n}. Sismo M{mag:.1f}, {_limpio(c[2].get_text(' '))}"[:500],
                "message":   f"Sismo M{mag:.1f}, profundidad {datos.get('Prof', '?')} km.",
                "issued_at": emitido.isoformat(),
                "raw_data":  {"evento": ref[1], "n": int(n), "latitude": lat, "longitude": lon, "links": [f"{INOCAR}boletin.php?idef={ref[1]}&idbt={n}&tipeve=1"]},
            })
    if not leidas:
        raise ValueError("la página de INOCAR no contiene boletines reconocibles")
    return filas


def parse_dimar(html, desde):
    soup, filas, leidas = BeautifulSoup(html, "lxml"), [], 0
    for tr in soup.select("table tr"):
        c = tr.find_all("td")
        m = re.match(r"(\d{4}-\d\d-\d\d)\s+(\d\d?:\d\d)", _limpio(c[0].get_text(" "))) if len(c) >= 4 else None
        if not m:
            continue
        leidas += 1
        t = datetime.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H:%M").replace(tzinfo=HORA_CONTINENTAL).astimezone(timezone.utc)
        estados = re.findall(r"INFORMATIVO|VIGILANCIA|ADVERTENCIA|ALERTA|ALARMA|CANCELACI[ÓO]N", _limpio(c[2].get_text(" ")).upper())
        # DIMAR no indica la magnitud: los eventos que solo fueron informativos no se guardan
        if t < desde or all(nivel_boletin(e)[1] == "INFORMACION" for e in estados):
            continue
        lugar, links = _limpio(c[1].get_text(" ")).title(), [a["href"] for a in c[3].find_all("a", href=True)]
        lugar = re.sub(r"\b(Km|De|Del|Y)\b", lambda x: x[0].lower(), lugar)
        for n, est in enumerate(estados, 1):
            sev, tipo = nivel_boletin(est)
            filas.append({
                "id": f"dimar-{t:%Y%m%d%H%M}-{n}", "source_id": "dimar", "alert_type": tipo, "severity": sev,
                "title":     f"Colombia (DIMAR): {est.capitalize()}, boletín n.º {n}. Sismo a {lugar}"[:500],
                "message":   "", "issued_at": t.isoformat(),
                "raw_data":  {"evento": f"{t:%Y%m%d%H%M}", "n": n, "links": links[n - 1:n]},
            })
    if not leidas:
        raise ValueError("la página de DIMAR no contiene boletines reconocibles")
    return filas


# ═══════════════════════════════════════════
#  LECTURA Y GUARDADO
# ═══════════════════════════════════════════

def _guardar_sismos(supabase, crudos, construir):
    """No guarda la copia de un sismo que USGS o EMSC ya informaron."""
    if not crudos:
        return 0
    horas = [_t(x["event_time"]) for x in crudos]
    ya = (supabase.table("earthquakes").select("source_id,magnitude,latitude,longitude,event_time")
          .in_("source_id", ["usgs", "emsc"]).gte("magnitude", 2.8)
          .gte("event_time", (min(horas) - timedelta(minutes=3)).isoformat())
          .lte("event_time", (max(horas) + timedelta(minutes=3)).isoformat()).limit(1000).execute()).data or []
    filas = [construir(**x) for x in crudos if not any(mismo_sismo(x, o) for o in ya)]
    if filas:
        supabase.table("earthquakes").upsert(filas, on_conflict="id").execute()
    return len(filas)


def _guardar_alertas(supabase, filas):
    guardadas, fallo = 0, None
    for f in filas:                     # una a una: un choque no hace perder las demás
        try:
            supabase.table("tsunami_alerts").upsert([f], on_conflict="id").execute()
            guardadas += 1
        except Exception as e:
            fallo = e
            logger.warning(f"Boletín {f['id']} no guardado: {e!r}")
    if filas and not guardadas:
        raise fallo
    return guardadas


async def fetch_pacifico(supabase, log_fetch, construir_sismo, en_pacifico):
    """Lee las seis fuentes. `construir_sismo` es build_earthquake_record de main.py."""
    ahora     = datetime.now(timezone.utc)
    d_sismos  = ahora - timedelta(days=DIAS_SISMOS)
    d_boletin = ahora - timedelta(days=DIAS_BOLETINES)

    fuentes = {
        "jma_sismo":   (f"{JMA}/quake/data/list.json",   None, lambda r: parse_jma_sismos(r.json(), d_sismos), True),
        "bmkg":        (BMKG_URL,                        None, lambda r: parse_bmkg(r.json(), d_sismos), True),
        "ga":          (GA_URL, {"service": "WFS", "request": "getfeature", "typeNames": "earthquakes:earthquakes_seven_days",
                                 "outputFormat": "application/json"}, lambda r: parse_ga(r.json(), d_sismos, en_pacifico), True),
        "jma_tsunami": (f"{JMA}/tsunami/data/list.json", None, lambda r: parse_jma_tsunami(r.json(), d_boletin), False),
        "inocar":      (f"{INOCAR}eventos.php",          None, lambda r: parse_inocar(r.text, d_boletin), False),
        "dimar":       (DIMAR,                           None, lambda r: parse_dimar(r.text, d_boletin), False),
    }

    async with httpx.AsyncClient(timeout=45, headers=HEADERS, follow_redirects=True) as c:
        async def una(sid, url, params, leer, es_sismo):
            ini = time.time()
            try:
                r = await c.get(url, params=params)
                r.raise_for_status()
                filas = await asyncio.to_thread(leer, r)
                n = await (asyncio.to_thread(_guardar_sismos, supabase, filas, construir_sismo) if es_sismo
                           else asyncio.to_thread(_guardar_alertas, supabase, filas))
                await log_fetch(sid, "success", n, duration_ms=int((time.time() - ini) * 1000))
                marcar_fuente(supabase, sid)
                logger.info(f"🌏 {sid}: {n} guardados de {len(filas)} leídos")
            except Exception as e:
                logger.error(f"🌏 {sid} error: {e!r}")
                await log_fetch(sid, "error", error=repr(e)[:300], duration_ms=int((time.time() - ini) * 1000))
                marcar_fuente(supabase, sid, ok=False)

        await asyncio.gather(*(una(sid, *f) for sid, f in fuentes.items()))
