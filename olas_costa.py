"""
olas_costa.py — v1.0
CNAT · Agitación del agua en la costa por la ola larga: las cuentas. MICROHELP © 2026

Una ola baja pero muy larga (17 a 22 segundos) casi no se nota mar afuera y empuja mucha agua en la orilla. Los mareógrafos lo
registran: agitación = desviación del nivel minuto a minuto respecto de su media de 11 minutos, mediana del tramo de 6 horas.
Aquí se estima cuántas veces lo habitual de cada puerto se agitará, a partir de los trenes de olas que pronostica la NOAA:

  agitación² = base + Σ c · Σ_trenes altura² · (período/14)^k        k = 0, 2, 4
Se promedian dos ajustes. El segundo suma W4: la ola larga del noroeste que la NOAA ve en las celdas del norte, arrastrada 24 horas
porque baja por la costa y el modelo mundial la pierde más al sur. A cada puerto le pega distinto (mucho a Paita, Callao y Pisco;
casi nada a Salaverry). Cada ajuste recupera la dispersión real (escala), que el promedio encoge.
"""

import math

TRENES  = (("SWELL1", "SWPER1", "SWDIR1"), ("SWELL2", "SWPER2", "SWDIR2"), ("SWELL3", "SWPER3", "SWDIR3"), ("WVHGT", "WVPER", "WVDIR"))
RASGOS  = ("H0", "H2", "H4", "W4")
NORTE   = ("tala2", "paita", "lobos")        # donde primero se ve la ola del noroeste
PUERTOS = ("paita", "lobos", "salav", "chimb", "chan", "call", "pisco", "sjuan", "mata")      # Talara e Ilo no miden bien la agitación
LIMITES = (1.3, 1.8)                 # veces lo habitual: agitado y muy agitado (criterio de OceanWatch, no es oficial)


def trenes(q):
    """{campo de la NOAA: valor} → [H0, H2, H4, N4]: energía de todos los trenes y, aparte, la larga del noroeste"""
    e = [0.0] * 4
    for h, t, d in TRENES:
        h, t, d = q.get(h), q.get(t), q.get(d)
        if h and t and d is not None:
            for i, k in enumerate((0, 2, 4)):
                e[i] += h * h * (t / 14) ** k
            if d >= 265 or d < 30:
                e[3] += h * h * (t / 14) ** 4
    return e


def rasgos(serie):
    """[{puerto: {campo: valor}} o None, uno cada 6 horas] → lo mismo con los cuatro rasgos por puerto"""
    e = [{p: trenes(q) for p, q in (x or {}).items()} for x in serie]
    n = [max((x[p][3] for p in NORTE if p in x), default=0.0) for x in e]
    return [{p: v[:3] + [max(n[max(0, i - 3):i + 1])] for p, v in x.items()} for i, x in enumerate(e)]


def agitacion(m, puerto, x):
    """→ veces lo habitual de ese puerto"""
    p, s = m["puertos"][puerto], 0.0
    for a in ("base", "larga"):
        v = 0.5 * math.log(max(1e-6, p[a][0] + sum(c * r for c, r in zip(p[a][1:], x))))
        s += p["centro"] + (v - p["media_" + a]) * m["escala_" + a]
    return min(6.0, max(0.2, math.exp(s / 2)))


def revisar_costa(m):
    """Un modelo con números absurdos no entra: ValueError."""
    ok = lambda x, a, b: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and a <= x <= b
    if not isinstance(m, dict) or set(m) != {"version", "hasta", "tramos", "escala_base", "escala_larga", "puertos"} or set(m["puertos"]) != set(PUERTOS):
        raise ValueError("costa: campos")
    if not (ok(m["escala_base"], 0.8, 2.5) and ok(m["escala_larga"], 0.8, 2.5)):
        raise ValueError("costa: escala")
    for n, p in m["puertos"].items():
        if set(p) != {"base", "larga", "media_base", "media_larga", "centro", "habitual_cm"} or len(p["base"]) != 4 or len(p["larga"]) != 5:
            raise ValueError(f"costa: {n}")
        if not all(ok(x, 0, 50) for x in p["base"] + p["larga"]) or not all(ok(p[k], -2, 2) for k in ("media_base", "media_larga", "centro")) or not ok(p["habitual_cm"], 0.3, 20):
            raise ValueError(f"costa: números de {n}")
        calma, grande = (agitacion(m, n, trenes({"SWELL1": h, "SWPER1": t, "SWDIR1": 215})) for h, t in ((0.8, 12), (2.5, 19)))
        if not (calma < 1.3 and grande > calma):
            raise ValueError(f"costa: {n} no responde a la ola")
    return m
