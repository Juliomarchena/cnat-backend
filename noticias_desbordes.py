"""
noticias_desbordes.py — v1.0
CNAT · Lee la prensa peruana y anota solo los desbordes en el registro del que aprenden los límites. MICROHELP © 2026

Dos veces al día busca en Google Noticias y en los canales de noticias de diarios peruanos. Un desborde entra al registro sin que nadie
lo confirme, y solo si dos medios distintos cuentan que el mar se salió en la zona del mismo puerto. Un aviso de oleaje no es un desborde:
el titular tiene que decir que el mar inundó, invadió o destruyó algo. Lo que un administrador anuló no se vuelve a anotar.
Es una pieza aparte: si falla, no afecta al tablero, a la sirena ni a Telegram.
"""

import asyncio
import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlencode

import feedparser
import httpx

logger = logging.getLogger("cnat.noticias")

BUSQUEDAS = ("oleaje inunda", "oleaje mar ingresó viviendas", "mar invade calles oleaje", "oleaje daños malecón", "oleaje destruye embarcaciones",
             "oleaje Pisco San Andrés Paracas", "oleaje Colán Paita", "oleaje Callao La Punta Costa Verde", "oleaje Chimbote Tortugas",
             "oleaje Huanchaco Trujillo", "oleaje Chancay Huacho", "oleaje Camaná Mollendo Matarani")
CANALES   = (("Correo", "https://diariocorreo.pe/arcio/rss/"), ("RPP", "https://rpp.pe/rss"), ("Andina", "https://andina.pe/agencia/rss.aspx"),
             ("La Opinión Ica", "https://diariolaopinion.pe/feed/"), ("Diario de Chimbote", "https://diariodechimbote.com/feed/"))
# Puerto con mareógrafo más cercano a cada lugar. Tumbes, Máncora y Talara quedan fuera: ahí no hay cálculo.
LUGARES = {
    "paita": r"paita|colan\b|yacila|la islilla", "salav": r"salaverry|huanchaco|las delicias|buenos aires.*trujillo|trujillo|pacasmayo",
    "chimb": r"chimbote|tortugas|casma\b|samanco|el dorado|besique", "chan": r"chancay|huacho|huaura|vegueta",
    "call": r"callao|la punta\b|costa verde|miraflores|chorrillos|la herradura|barranco|ventanilla",
    "pisco": r"\bpisco|tambo de mora|chincha\b|cerro azul|paracas|el chaco|lagunillas?|laguna grande|san andres.*(ica|puerto|pescador)|(puerto|caleta|distrito) (de )?san andres",
    "sjuan": r"marcona", "mata": r"matarani|mollendo|camana|\bmejia\b"}
MAR   = r"olea[jg]|\bolas\b|\bel mar\b|salida del mar|ingreso del mar|agua de mar|marejada"
HECHO = r"inund|invad|invasion|ingres[oa] (a|el mar|del mar)|ingreso del mar|salida del mar|se sal(e|io)|desbord|destru|derrib|arras[aoó]|colaps|alcanza|anega|aniego|danos|golpea.*(viviendas|muelle|malecon|negocios|restaurantes)|se llev[oa]|dana (el|la|los|las|tramos|carretera)|afecta (carretera|viviendas|negocios|casas|a las casas|calles)"
# Lo que se anuncia, se recuerda o pasó en otro lado
NO    = r"podria[n]?\b.*(inund|invad)|riesgo de|simulacro|hace \d+ anos|aniversario|recuerda|colombia|chile|ecuador|espana|mexico|ahog|hasta cuando|que significa|por que|tsunami|maremoto|recomendaciones"


def plano(t):
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def leer_titular(t):
    """Titular → puertos donde cuenta que el mar se salió (puede ser ninguno)"""
    t = re.sub(r"\s+", " ", plano(t))[:400]
    if not (re.search(MAR, t) and re.search(HECHO, t)) or re.search(NO, t):
        return []
    return [p for p, r in LUGARES.items() if re.search(r, t)]


def juntar(notas):
    """[(fecha y hora, titular, medio, enlace)] → [{puerto, desde, hasta, medios, enlace, titular}]: mismo puerto, con a lo más un día entre
    noticia y noticia, y dos medios distintos."""
    por = {}
    for t, titular, medio, enlace in notas:
        m = plano(medio).split(" ")[0].replace(".pe", "").replace(".com", "")
        if m in ("facebook", "youtube", "instagram", "tiktok", "x"):      # una red social repite, no confirma
            continue
        for p in leer_titular(titular):
            por.setdefault(p, []).append(((t - timedelta(hours=5)).date(), m, medio, enlace, titular))
    r = []
    for p, v in por.items():
        v.sort(key=lambda x: x[0])
        g = [[v[0]]]
        for x in v[1:]:
            (g[-1].append(x) if x[0] - g[-1][-1][0] <= timedelta(days=1) else g.append([x]))
        for q in g:
            medios = {x[1]: x[2] for x in q}
            if len(medios) >= 2:
                r.append({"puerto": p, "desde": q[0][0], "hasta": min(q[-1][0], q[0][0] + timedelta(days=14)), "medios": list(medios.values()), "enlace": q[0][3], "titular": q[0][4]})
    return r


async def bajar(desde):
    """Noticias publicadas desde esa fecha. Una fuente que falla no detiene a las demás."""
    notas, malas = {}, 0
    async with httpx.AsyncClient(timeout=30, follow_redirects=True, headers={"User-Agent": "OceanWatch-CNAT/1.0 (MICROHELP, Lima)"}) as c:
        urls = [(None, "https://news.google.com/rss/search?" + urlencode({"q": f"{q} when:3d", "hl": "es-419", "gl": "PE", "ceid": "PE:es-419"})) for q in BUSQUEDAS]
        for medio, u in [*urls, *CANALES]:
            try:
                r = await c.get(u)
                r.raise_for_status()
                for e in (await asyncio.to_thread(feedparser.parse, r.content)).entries[:100]:
                    t = parsedate_to_datetime(e.get("published", ""))
                    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
                    fuente = medio or (e.get("source") or {}).get("title", "")
                    if t >= desde and fuente and e.get("link", "").startswith("https://"):
                        notas[e["link"]] = (t, e.get("title", ""), fuente, e["link"])
            except Exception as x:
                malas += 1
                logger.warning(f"📰 {medio or 'Google Noticias'}: {x!r}"[:200])
            await asyncio.sleep(3)
    if malas > len(urls):
        raise RuntimeError(f"{malas} fuentes de noticias sin respuesta")
    return list(notas.values())


def anotar(supabase, casos):
    """Agrega lo nuevo o alarga lo que ya estaba. Devuelve cuántos cambió."""
    n = 0
    for x in casos:
        a, b = x["desde"].isoformat(), x["hasta"].isoformat()
        ya = (supabase.table("desbordes").select("id,desde,hasta,anulado").eq("puerto", x["puerto"])
              .lte("desde", (x["hasta"] + timedelta(days=1)).isoformat()).gte("hasta", (x["desde"] - timedelta(days=1)).isoformat()).execute()).data or []
        if any(y["anulado"] for y in ya):
            continue
        if ya:
            y = max(ya, key=lambda y: y["hasta"])
            tope = (datetime.fromisoformat(y["desde"]) + timedelta(days=14)).date().isoformat()
            if min(b, tope) > y["hasta"]:
                supabase.table("desbordes").update({"hasta": min(b, tope)}).eq("id", y["id"]).execute()
                n += 1
            continue
        lugar  = re.sub(r"\s+", " ", x["titular"]).rsplit(" - ", 1)[0][:117]
        fuente = ", ".join(x["medios"][:4])[:120]
        supabase.table("desbordes").insert({"puerto": x["puerto"], "desde": a, "hasta": b, "lugar": lugar,
                                            "fuente": f"{fuente} | {x['enlace']}" if len(x["enlace"]) < 370 else fuente}).execute()
        n += 1
    return n


async def barrer_noticias(supabase):
    try:
        notas = await bajar(datetime.now(timezone.utc) - timedelta(days=3))
        casos = juntar(notas)
        n = await asyncio.to_thread(anotar, supabase, casos)
        logger.info(f"📰 Desbordes en la prensa: {len(notas)} noticias, {len(casos)} casos con dos medios, {n} anotados")
    except Exception as e:
        logger.error(f"📰 Desbordes en la prensa: {e!r}")
