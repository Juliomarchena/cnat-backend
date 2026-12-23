"""
olas_costa.py — v1.0
CNAT · Agitación del agua en la costa por la ola larga: las cuentas. MICROHELP © 2026

Una ola baja pero muy larga (17 a 22 segundos) casi no se nota mar afuera y empuja mucha agua en la orilla. Los mareógrafos lo
registran: agitación = desviación del nivel minuto a minuto respecto de su media de 11 minutos, mediana del tramo de 6 horas.
Aquí se estima cuántas veces lo habitual de cada puerto se agitará, a partir de los trenes de olas que pronostica la NOAA:

  agitación² = base + Σ c · Σ_trenes altura² · (período/14)^k        k = 0, 2, 4;  S: del sur y oeste,  N: del noroeste y norte
  Se promedian dos ajustes (con y sin rumbo) y se devuelve la dispersión real (escala), que el promedio encoge.
"""

import math

TRENES  = (("SWELL1", "SWPER1", "SWDIR1"), ("SWELL2", "SWPER2", "SWDIR2"), ("SWELL3", "SWPER3", "SWDIR3"), ("WVHGT", "WVPER", "WVDIR"))
RASGOS  = ("S0", "S2", "S4", "N0", "N2", "N4")
PUERTOS = ("paita", "lobos", "salav", "chimb", "chan", "call", "pisco", "sjuan", "mata")      # Talara e Ilo no miden bien la agitación
LIMITES = (1.3, 1.8)                 # veces lo habitual: agitado y muy agitado (criterio de OceanWatch, no es oficial)


def rasgos(q):
    """{campo de la NOAA: valor} → los seis rasgos"""
    e = dict.fromkeys(RASGOS, 0.0)
    for h, t, d in TRENES:
        h, t, d = q.get(h), q.get(t), q.get(d)
        if h and t and d is not None:
            n = "N" if d >= 265 or d < 30 else "S"
            for k in (0, 2, 4):
                e[f"{n}{k}"] += h * h * (t / 14) ** k
    return e


def agitacion(m, puerto, e):
    """→ veces lo habitual de ese puerto"""
    p = m["puertos"][puerto]
    x = [1.0] + [e[r] for r in RASGOS]
    v = sum(math.log(math.sqrt(max(1e-6, sum(a * b for a, b in zip(c, x))))) for c in (p["sin_rumbo"], p["con_rumbo"])) / 2
    return min(6.0, max(0.2, math.exp(p["centro"] + (v - p["media"]) * m["escala"])))


def revisar_costa(m):
    """Un modelo con números absurdos no entra: ValueError."""
    ok = lambda x, a, b: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and a <= x <= b
    if not isinstance(m, dict) or set(m) != {"version", "hasta", "tramos", "escala", "puertos"} or not ok(m["escala"], 0.8, 2.5) or set(m["puertos"]) != set(PUERTOS):
        raise ValueError("costa: campos")
    for n, p in m["puertos"].items():
        if set(p) != {"sin_rumbo", "con_rumbo", "media", "centro"} or not (ok(p["media"], -2, 2) and ok(p["centro"], -1, 1)):
            raise ValueError(f"costa: {n}")
        if any(len(p[c]) != 7 or not all(ok(x, 0, 50) for x in p[c]) for c in ("sin_rumbo", "con_rumbo")):
            raise ValueError(f"costa: coeficientes de {n}")
        calma, larga = (agitacion(m, n, rasgos({"SWELL1": h, "SWPER1": t, "SWDIR1": 215})) for h, t in ((0.8, 12), (2.5, 19)))
        if not (calma < 1.3 and larga > calma):
            raise ValueError(f"costa: {n} no responde a la ola")
    return m
