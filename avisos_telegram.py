"""
avisos_telegram.py — v1.11
CNAT - Centro Nacional de Alerta de Tsunamis
Avisos de lo más importante al celular, por un bot privado de Telegram
MICROHELP © 2026

Avisa: sismos fuertes (el criterio de la sirena), avisos de tsunami y su cancelación, avisos de oleaje
de la Marina, nivel del mar sobre el límite y fuentes críticas sin datos por más de una hora.

- Variables: OCEANWATCH_BOT_TOKEN y TELEGRAM_CODIGO. Sin la primera queda apagado; sin la segunda nadie nuevo se vincula.
- La dirección de Telegram lleva el token: nunca se escribe en los registros (ver _SinToken y _sin_token).
- Cada aviso se reserva en `telegram_avisos` antes de enviarse: no se repite aunque el servidor se reinicie.
- Un fallo de Telegram o de sus tablas se registra y no detiene la ingesta.
"""

import os
import re
import html
import time
import hmac
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import httpx

from fuentes_pacifico import _km, _raw, _t, fuente_en_linea, marcar_vigentes

logger = logging.getLogger("cnat.telegram")

TOKEN  = os.getenv("OCEANWATCH_BOT_TOKEN", "").strip()
CODIGO = os.getenv("TELEGRAM_CODIGO", "").strip()
WEB    = "https://cnat-frontend.vercel.app"
PIE    = ("Aviso automático de OceanWatch. No reemplaza al aviso oficial de la Marina de Guerra del Perú (DHN).\n"
          f'<a href="{WEB}">Abrir OceanWatch</a>')

MIN_PERU, MIN_PACIFICO, MIN_MUNDO = 5.5, 7.0, 7.5     # iguales a criterioSirena.js del frontend
LARGO_CODIGO  = 8                                     # un código más corto se adivina: no se acepta
CRITICAS      = {"usgs": "Sismos de Estados Unidos (USGS)", "ptwc": "Centro de Alerta de Tsunamis del Pacífico (PTWC)",
                 "igp": "Sismos del Perú (IGP)", "ioc_peru_tide": "Mareógrafos del Perú"}
HORAS_CAIDA   = 1
LIMA          = timezone(timedelta(hours=-5))
DIAS          = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]

_offset, _fallos, _caidas, _aviso_error = None, {}, {}, 0.0


def activo():
    return bool(TOKEN)


# ═══════════════════════════════════════════
#  EL TOKEN NO SALE A LOS REGISTROS
# ═══════════════════════════════════════════

class _SinToken(logging.Filter):
    """httpx registra cada dirección que visita y la de Telegram lleva el token."""
    def filter(self, r):
        return "api.telegram.org" not in r.getMessage()


for _n in ("httpx", "httpcore", "httpcore.http11", "httpcore.connection"):
    logging.getLogger(_n).addFilter(_SinToken())


def _sin_token(e):
    s = re.sub(r"bot\d+:[\w-]+", "bot***", repr(e))
    return (s.replace(TOKEN, "***") if TOKEN else s)[:200]


def _error(donde, e):
    """Un registro cada 10 minutos: si Telegram o las tablas no están, no se inunda el registro."""
    global _aviso_error
    if time.time() - _aviso_error > 600:
        _aviso_error = time.time()
        logger.warning(f"📱 Telegram, {donde}: {_sin_token(e)}")


async def _tg(cliente, metodo, **datos):
    """→ (código HTTP, respuesta). Nunca lanza un error con la dirección dentro."""
    try:
        r = await cliente.post(f"https://api.telegram.org/bot{TOKEN}/{metodo}", json=datos)
        return r.status_code, r.json()
    except Exception as e:
        _error(metodo, e)
        return 0, {}


# ═══════════════════════════════════════════
#  TEXTO
# ═══════════════════════════════════════════

def _e(v):
    return html.escape(str(v if v not in (None, "") else "sin dato"), quote=False)


def hora_lima(v):
    t = (v if isinstance(v, datetime) else _t(v)).astimezone(LIMA)
    return f"{DIAS[t.weekday()]} {t:%d/%m}, {t.hour % 12 or 12}:{t:%M} {'a. m.' if t.hour < 12 else 'p. m.'}"


def _fecha(v):
    return f"{v[8:10]}/{v[5:7]}" if v else "sin fecha"


# ═══════════════════════════════════════════
#  SISMOS
# ═══════════════════════════════════════════

FUENTES = {"usgs": "USGS, Estados Unidos", "emsc": "EMSC, Europa", "igp": "IGP, Perú", "jma_sismo": "JMA, Japón", "ga": "Geoscience Australia"}
VECINOS = re.compile(r"\b(ecuador|chile|bolivia|brazil|brasil|colombia|argentina)\b", re.I)


def es_peru(s):
    lugar = s.get("place") or ""
    if s["source_id"] == "igp" or re.search(r"\bper[uú]\b", lugar, re.I):
        # "Peru-Ecuador border region" cuenta como Perú: ante la duda, se avisa
        return True
    return not VECINOS.search(lugar) and -18.5 <= s["latitude"] <= -3.3 and -84 <= s["longitude"] <= -70


def es_pacifico(s):
    a, o = s["latitude"], s["longitude"]
    return -65 <= a <= 66 and (o >= 115 or o <= -67) and not (a > 9 and -84 < o <= -67)   # sin el Caribe


def merece_aviso(s):
    """Mismo criterio que la sirena. BMKG (Indonesia) publica magnitudes preliminares altas: sola no avisa."""
    if s["source_id"] == "bmkg":
        return False
    m = float(s["magnitude"])
    return m >= MIN_MUNDO or (m >= MIN_PERU and es_peru(s)) or (m >= MIN_PACIFICO and es_pacifico(s))


def mismo(a, b):
    """El mismo sismo en dos agencias. Con magnitudes muy distintas no se unen: uno grande no se oculta detrás de uno pequeño."""
    return (abs((_t(a["event_time"]) - _t(b["event_time"])).total_seconds()) < 180 and _km(a, b) < 300
            and abs(float(a["magnitude"]) - float(b["magnitude"])) <= 1.2)


def de_igp(t):
    """Reporte del IGP con la forma de los demás sismos. La hora del sismo está en el texto; published_at es la del mensaje."""
    if None in (t.get("magnitude"), t.get("latitude"), t.get("longitude")):
        return None
    m = re.search(r"Hora Local:\s*(\d{2})/(\d{2})/(\d{4})\s*,\s*(\d{2}:\d{2}:\d{2})", t.get("raw_text") or "")
    return {"id": f"igp-{t['id']}", "source_id": "igp", "magnitude": t["magnitude"], "depth_km": t.get("depth_km"), "place": t.get("lugar"),
            "latitude": float(t["latitude"]), "longitude": float(t["longitude"]),
            "event_time": f"{m[3]}-{m[2]}-{m[1]}T{m[4]}-05:00" if m else t["published_at"]}


def texto_sismo(s):
    zona = "en el Perú" if es_peru(s) else "en el Pacífico" if es_pacifico(s) else "en el mundo"
    prof = f"{float(s['depth_km']):.0f} km" if s.get("depth_km") is not None else "sin dato"
    return (f"🚨 <b>SISMO FUERTE {zona.upper()}: M{float(s['magnitude']):.1f}</b>\n"
            f"📍 {_e(s.get('place'))}\n🕒 {hora_lima(s['event_time'])} (hora de Lima)\n⬇️ Profundidad: {prof}\n"
            f"Fuente: {FUENTES.get(s['source_id'], _e(s['source_id']).upper())}\n\n"
            "Este mensaje avisa del sismo. No confirma un tsunami.")


# ═══════════════════════════════════════════
#  TSUNAMIS
# ═══════════════════════════════════════════

CENTRO = {"ptwc": "Centro de Alerta de Tsunamis de la NOAA, Estados Unidos", "jma_tsunami": "Agencia Meteorológica de Japón (JMA)",
          "inocar": "INOCAR, Ecuador", "dimar": "DIMAR, Colombia"}


def tsunamis(alertas, previos, inicio, ahora):
    """→ [(clave, texto, datos)]. `previos`: último aviso enviado por evento, {evento: tipo}."""
    alertas, salen, ultimo = marcar_vigentes(alertas, ahora), [], {}
    for a in alertas:
        ev = f"{a['source_id']}|{_raw(a).get('evento') or a['id']}"
        o  = (_t(a["issued_at"]), _raw(a).get("n") or 0)
        if ev not in ultimo or o > ultimo[ev][0]:
            ultimo[ev] = (o, a)
    for ev, ((_, n), a) in ultimo.items():
        antes, tipo = previos.get(ev), a["alert_type"]
        datos = {"evento": ev, "tipo": tipo}
        lugar = f"{_e(a.get('title'))}\n🕒 {hora_lima(a['issued_at'])} (hora de Lima)\nFuente: {CENTRO.get(a['source_id'], _e(a['source_id']))}"
        if a["vigente"] and _t(a["issued_at"]) > inicio and antes != tipo:
            cambio = "" if antes in (None, "INFORMACION") else f" (antes: {antes.lower()})"
            salen.append((f"tsunami|{ev}|{n}|{tipo}",
                          f"🌊 <b>{tipo} DE TSUNAMI VIGENTE{cambio}</b>\n{lugar}\n\n"
                          "La emite otro país o el centro del Pacífico. Para el Perú decide la Marina: revisa su aviso oficial.", datos))
        elif tipo == "INFORMACION" and antes in ("ALERTA", "ALARMA"):
            salen.append((f"tsunami|{ev}|{n}|fin", f"✅ <b>AVISO DE TSUNAMI LEVANTADO</b>\n{lugar}\n\n"
                          "El centro que lo emitió lo canceló o lo bajó a informativo.", datos))
    return salen


# ═══════════════════════════════════════════
#  MAR Y FUENTES
# ═══════════════════════════════════════════

def texto_oleaje(a):
    from mar import zonas_del_aviso
    zonas = "\n\n".join(f"<b>{_e(z['zona'])}</b>: {_e(z['detalle'][:420])}{'…' if len(z['detalle']) > 420 else ''}" for z in zonas_del_aviso(a.get("texto")))
    return (f"🌊 <b>AVISO DE OLEAJE DE LA MARINA N.° {_e(a.get('numero'))}</b>\nVálido del {_fecha(a.get('valido_desde'))} al {_fecha(a.get('valido_hasta'))}"
            + (f"\n\n{zonas}" if zonas else "") + '\n\n<a href="https://www.dhn.mil.pe/portal/avisos-especiales">Leer el aviso oficial</a>')


def texto_mar(filas):
    lineas = "\n".join(f"• {_e(f.get('nombre') or f['station_code'])}: {round(100 * float(f['sobre_max_m']))} cm sobre su máximo habitual" if f.get("sobre_max_m") is not None
                       else f"• {_e(f.get('nombre') or f['station_code'])}" for f in filas)
    return f"📈 <b>NIVEL DEL MAR SOBRE EL LÍMITE</b>\n{lineas}\n🕒 Desde: {hora_lima(min(f['inicio'] for f in filas))} (hora de Lima)"


def caidas(sanas, previos, ahora):
    """`sanas`: {fuente: última lectura buena, o True/False}. `previos`: {fuente: 'caida'|'ok'}. → [(clave, texto, datos)]"""
    salen = []
    for sid, nombre in CRITICAS.items():
        v = sanas.get(sid)
        if v is None:
            continue
        if isinstance(v, bool):                         # el IGP no guarda su última lectura buena: se cuenta desde que se le ve caído
            if v:
                _caidas.pop(sid, None)
            desde = ahora if v else _caidas.setdefault(sid, ahora)
        else:
            desde = v
        caida, estaba = ahora - desde > timedelta(hours=HORAS_CAIDA), previos.get(sid) == "caida"
        if caida and not estaba:
            salen.append((f"fuente|{sid}|caida|{desde:%Y%m%d%H%M}", f"⚠️ <b>FUENTE SIN DATOS</b>\n{nombre}\nNo llegan datos desde: {hora_lima(desde)} (hora de Lima).\n\n"
                          "Mientras dure, OceanWatch no recibe lo que publica esa fuente.", {"fuente": sid, "estado": "caida"}))
        elif estaba and ahora - desde <= timedelta(minutes=20) and v is not False:
            salen.append((f"fuente|{sid}|ok|{ahora:%Y%m%d%H%M}", f"✅ <b>FUENTE RECUPERADA</b>\n{nombre} vuelve a entregar datos.", {"fuente": sid, "estado": "ok"}))
    return salen


# ═══════════════════════════════════════════
#  RESERVA Y ENVÍO
# ═══════════════════════════════════════════

def _reservar(sb, chats, clave, tipo, texto, datos=None):
    """Guarda el aviso antes de enviarlo. None si ya existía: la clave única impide repetirlo."""
    r = (sb.table("telegram_avisos").upsert({"clave": clave, "tipo": tipo, "texto": texto, "datos": datos or {}, "pendientes": chats},
                                            on_conflict="clave", ignore_duplicates=True).execute()).data
    return r[0] if r else None


def _destinos(suscritos, tipo, ahora):
    """El silencio no calla los avisos de tsunami."""
    return [s["chat_id"] for s in suscritos if tipo == "tsunami" or not s.get("silenciado_hasta") or _t(s["silenciado_hasta"]) <= ahora]


def revisar(sb, ahora=None):
    """Compara lo que hay en la base con lo ya avisado y reserva lo nuevo. Devuelve los avisos por enviar."""
    ahora = ahora or datetime.now(timezone.utc)
    suscritos = (sb.table("telegram_suscriptores").select("*").eq("activo", True).execute()).data or []
    # Línea de partida: lo ocurrido antes de encender el bot no se envía
    sb.table("telegram_avisos").upsert({"clave": "inicio", "tipo": "inicio", "texto": "", "creado": ahora.isoformat()}, on_conflict="clave", ignore_duplicates=True).execute()
    inicio  = _t(sb.table("telegram_avisos").select("creado").eq("clave", "inicio").execute().data[0]["creado"])
    previos = (sb.table("telegram_avisos").select("clave,tipo,datos,creado").gte("creado", (ahora - timedelta(days=30)).isoformat())
               .neq("tipo", "inicio").order("creado", desc=True).limit(500).execute()).data or []
    nuevos, claves = [], {p["clave"] for p in previos}

    def reservar(clave, tipo, texto, datos=None):
        if clave not in claves:
            f = _reservar(sb, _destinos(suscritos, tipo, ahora), clave, tipo, f"{texto}\n\n{PIE}", datos)
            claves.add(clave)
            if f:
                nuevos.append(f)

    def bloque(nombre, hacer):                          # si una parte falla, las demás siguen
        try:
            hacer()
        except Exception as e:
            _error(nombre, e)

    def sismos():
        desde = max(inicio, ahora - timedelta(hours=2))
        filas = (sb.table("earthquakes").select("id,source_id,magnitude,depth_km,latitude,longitude,place,event_time")
                 .gte("event_time", desde.isoformat()).gte("magnitude", MIN_PERU).order("event_time").limit(200).execute()).data or []
        igp   = (sb.table("igp_tweets").select("id,published_at,magnitude,depth_km,latitude,longitude,lugar,raw_text")
                 .gte("published_at", desde.isoformat()).gte("magnitude", MIN_PERU).order("published_at").limit(50).execute()).data or []
        vistos = [p["datos"] for p in previos if p["tipo"] == "sismo"]
        for s in [x for x in map(de_igp, igp) if x] + filas:     # en el Perú manda el dato del IGP
            s = {**s, "latitude": float(s["latitude"]), "longitude": float(s["longitude"])}
            if _t(s["event_time"]) < desde or not merece_aviso(s) or any(mismo(s, v) for v in vistos):
                continue
            datos = {k: s[k] for k in ("source_id", "magnitude", "latitude", "longitude", "event_time")}
            vistos.append(datos)
            reservar(f"sismo|{s['id']}", "sismo", texto_sismo(s), datos)

    def olas_tsunami():
        filas = (sb.table("tsunami_alerts").select("*").order("issued_at", desc=True).limit(100).execute()).data or []
        antes = {}
        for p in previos:                               # vienen del más nuevo al más viejo
            if p["tipo"] == "tsunami":
                antes.setdefault(p["datos"]["evento"], p["datos"]["tipo"])
        for clave, texto, datos in tsunamis(filas, antes, inicio, ahora):
            reservar(clave, "tsunami", texto, datos)

    def oleaje():
        hoy = ahora.astimezone(LIMA).date().isoformat()
        for a in (sb.table("dhn_avisos").select("*").eq("tipo", "oleaje").gte("valido_hasta", hoy)
                  .gt("primera_lectura", inicio.isoformat()).order("primera_lectura").limit(5).execute()).data or []:
            reservar(f"dhn|{a['id']}", "oleaje", texto_oleaje(a))

    def nivel():
        filas = (sb.table("sea_level_alerts").select("*").is_("fin", "null").gt("creado", inicio.isoformat()).order("inicio").limit(20).execute()).data or []
        filas = [f for f in filas if f["id"] not in {i for p in previos if p["tipo"] == "mar" for i in p["datos"].get("ids", [])}]
        if filas:                                       # varios puertos a la vez: un solo mensaje
            ids = sorted(f["id"] for f in filas)
            reservar(f"mar|{'-'.join(map(str, ids))}", "mar", texto_mar(filas), {"ids": ids})

    def fuentes():
        sanas = {}
        for sid in ("usgs", "ptwc", "ioc_peru_tide"):
            u = (sb.table("fetch_log").select("fetched_at").eq("source_id", sid).eq("status", "success").gt("records_fetched", 0)
                 .order("fetched_at", desc=True).limit(1).execute()).data
            sanas[sid] = _t(u[0]["fetched_at"]) if u else None
        igp = (sb.table("sources").select("*").eq("id", "igp").execute()).data
        sanas["igp"] = fuente_en_linea(igp[0], ahora) if igp else None
        antes = {}
        for p in previos:
            if p["tipo"] == "fuente":
                antes.setdefault(p["datos"]["fuente"], p["datos"]["estado"])
        for clave, texto, datos in caidas(sanas, antes, ahora):
            reservar(clave, "fuente", texto, datos)

    for n, f in (("tsunamis", olas_tsunami), ("sismos", sismos), ("oleaje", oleaje), ("nivel del mar", nivel), ("fuentes", fuentes)):
        bloque(n, f)

    # Lo que quedó sin entregar se reintenta por 2 horas. Se espera 3 minutos por si otra copia del servidor lo está enviando
    atrasados = (sb.table("telegram_avisos").select("*").neq("pendientes", "[]").lt("creado", (ahora - timedelta(minutes=3)).isoformat())
                 .gte("creado", (ahora - timedelta(hours=2)).isoformat()).limit(20).execute()).data or []
    return nuevos + [a for a in atrasados if a["clave"] not in {n["clave"] for n in nuevos}]


async def enviar(cliente, chat, texto):
    """'ok', 'bloqueado' (la persona cerró el bot) o 'reintentar'."""
    cod, r = await _tg(cliente, "sendMessage", chat_id=chat, text=texto[:4000], parse_mode="HTML", link_preview_options={"is_disabled": True})
    if cod == 200:
        return "ok"
    if cod == 400:                                      # formato no aceptado: mejor sin negritas que sin aviso
        cod, r = await _tg(cliente, "sendMessage", chat_id=chat, text=html.unescape(re.sub(r"<[^>]+>", "", texto))[:4000])
        if cod == 200:
            return "ok"
    if cod == 403:
        return "bloqueado"
    if cod:
        _error("envío", Exception(f"HTTP {cod}: {r.get('description')}"))
    return "reintentar"


async def entregar(sb, cliente, aviso):
    quedan = []
    for chat in aviso["pendientes"]:
        x = await enviar(cliente, chat, aviso["texto"])
        if x == "bloqueado":
            await asyncio.to_thread(lambda c=chat: sb.table("telegram_suscriptores").update({"activo": False}).eq("chat_id", c).execute())
        elif x == "reintentar":
            quedan.append(chat)
    if quedan != aviso["pendientes"]:
        await asyncio.to_thread(lambda: sb.table("telegram_avisos").update({"pendientes": quedan}).eq("clave", aviso["clave"]).execute())


# ═══════════════════════════════════════════
#  MENSAJES QUE LLEGAN AL BOT
# ═══════════════════════════════════════════

AYUDA = ("📱 <b>OceanWatch</b>\nTe aviso de sismos fuertes (5.5 o más en el Perú, 7 o más en el Pacífico, 7.5 o más en el mundo), avisos de tsunami, "
         "oleaje anunciado por la Marina, nivel del mar sobre el límite y fuentes importantes sin datos.\n\n"
         "/estado: cómo está todo ahora\n/silenciar: sin avisos por 8 horas (o /silenciar 3 para 3 horas)\n/activar: vuelve a avisar\n/salir: deja de recibir avisos\n/ayuda: este mensaje\n\n"
         "Los avisos de tsunami llegan aunque esté en silencio.")


def estado(sb, ahora):
    fs  = [f for f in (sb.table("sources").select("*").execute()).data or [] if f.get("status") != "inactive"]
    mal = [f["name"] for f in fs if not fuente_en_linea(f, ahora)]
    al  = marcar_vigentes((sb.table("tsunami_alerts").select("*").order("issued_at", desc=True).limit(100).execute()).data or [], ahora)
    vig = [a for a in al if a["vigente"]]
    igp = (sb.table("igp_tweets").select("*").order("published_at", desc=True).limit(1).execute()).data
    hoy = ahora.astimezone(LIMA).date().isoformat()
    ola = (sb.table("dhn_avisos").select("numero,valido_hasta").eq("tipo", "oleaje").gte("valido_hasta", hoy).execute()).data or []
    mar = (sb.table("sea_level_alerts").select("nombre,station_code").is_("fin", "null").execute()).data or []
    s   = de_igp(igp[0]) if igp else None
    return "\n".join([
        f"📊 <b>OceanWatch, {hora_lima(ahora)}</b>",
        "🌊 Avisos de tsunami vigentes: " + ("; ".join(_e(a["title"]) for a in vig[:5]) if vig else "ninguno"),
        f"🇵🇪 Último sismo del IGP: M{float(s['magnitude']):.1f}, {_e(s['place'])}, {hora_lima(s['event_time'])}" if s else "🇵🇪 Último sismo del IGP: sin dato",
        "🌊 Oleaje de la Marina: " + (", ".join(f"aviso N.° {_e(a['numero'])}, hasta el {_fecha(a['valido_hasta'])}" for a in ola) if ola else "sin aviso vigente"),
        "📈 Nivel del mar sobre el límite: " + (", ".join(_e(m.get("nombre") or m["station_code"]) for m in mar) if mar else "ningún puerto"),
        f"🛰️ Fuentes en línea: {len(fs) - len(mal)} de {len(fs)}" + (f". Sin datos: {_e(', '.join(mal))}" if mal else ""),
        "", PIE])


def responder(sb, m, ahora=None):
    """Respuesta a un mensaje, o None para callar. Quien no está vinculado solo puede enviar el código."""
    ahora = ahora or datetime.now(timezone.utc)
    chat, texto = m.get("chat") or {}, (m.get("text") or "").strip()
    cid = chat.get("id")
    if chat.get("type") != "private" or not cid or not texto:
        return None                                     # en grupos cualquiera podría leer los avisos
    tabla = sb.table("telegram_suscriptores")
    fila  = (tabla.select("*").eq("chat_id", cid).eq("activo", True).execute()).data
    orden, _, resto = texto.partition(" ")
    orden = orden.split("@")[0].lower()

    if not fila:
        recientes = [t for t in _fallos.get(cid, []) if ahora - t < timedelta(hours=1)]
        if len(recientes) >= 5:
            return None                                 # demasiados intentos: silencio por una hora
        intento = resto.strip() if orden in ("/start", "/codigo") else texto
        if intento and len(CODIGO) >= LARGO_CODIGO and hmac.compare_digest(intento.encode(), CODIGO.encode()):
            _fallos.pop(cid, None)
            nombre = " ".join(filter(None, (chat.get("first_name"), chat.get("last_name"))))[:80]
            sb.table("telegram_suscriptores").upsert({"chat_id": cid, "nombre": nombre, "activo": True, "silenciado_hasta": None}, on_conflict="chat_id").execute()
            logger.info("📱 Telegram: un celular vinculado")
            return "✅ <b>Listo, este celular ya recibe los avisos de OceanWatch.</b>\nBorra tu mensaje con el código.\n\n" + AYUDA
        if intento:
            if len(_fallos) > 500:
                _fallos.clear()
            _fallos[cid] = recientes + [ahora]
        return "Este bot es privado. Escribe tu código de vinculación."

    if orden == "/estado":
        return estado(sb, ahora)
    if orden == "/silenciar":
        n = re.match(r"\d+", resto.strip())
        horas = min(72, max(1, int(n[0]))) if n else 8
        hasta = ahora + timedelta(hours=horas)
        tabla.update({"silenciado_hasta": hasta.isoformat()}).eq("chat_id", cid).execute()
        return f"🔕 Sin avisos hasta el {hora_lima(hasta)}. Los de tsunami sí te llegarán. Para volver antes: /activar"
    if orden == "/activar":
        tabla.update({"silenciado_hasta": None}).eq("chat_id", cid).execute()
        return "🔔 Avisos activados."
    if orden == "/salir":
        tabla.update({"activo": False}).eq("chat_id", cid).execute()
        return "Este celular ya no recibe avisos. Para volver, escribe tu código."
    return AYUDA


async def leer_mensajes(sb, cliente):
    """Sin webhook: se pregunta por mensajes nuevos. Lo pedido con un número mayor queda confirmado en Telegram."""
    global _offset
    for _ in range(5):
        cod, r = await _tg(cliente, "getUpdates", timeout=0, limit=50, allowed_updates=["message"], **({"offset": _offset} if _offset else {}))
        if cod == 409:                                  # otra copia del servidor está leyendo (pasa al publicar): sigue ella
            return
        if cod != 200:
            if cod:
                _error("lectura", Exception(f"HTTP {cod}: {r.get('description')}"))
            return
        if not r.get("result"):
            return
        for u in r["result"]:
            _offset = u["update_id"] + 1
            m = u.get("message") or {}
            try:
                t = await asyncio.to_thread(responder, sb, m)
                if t:
                    await enviar(cliente, m["chat"]["id"], t)
            except Exception as e:
                _error("respuesta", e)


async def ciclo_telegram(sb):
    """Cada minuto: lee lo que le escriben y envía lo nuevo. Nunca interrumpe a quien la llama."""
    if not activo():
        return
    try:
        async with httpx.AsyncClient(timeout=20) as cliente:
            await leer_mensajes(sb, cliente)
            for aviso in await asyncio.to_thread(revisar, sb):
                await entregar(sb, cliente, aviso)
    except Exception as e:
        _error("ciclo", e)
