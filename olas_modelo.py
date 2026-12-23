"""
olas_modelo.py — v1.0
CNAT · Las cuentas del pronóstico de oleaje de OceanWatch. MICROHELP © 2026

Parte del pronóstico GFS-Wave de la NOAA y lo corrige con lo que midieron los satélites (Copernicus Marine, L3) a menos de
100 km de cada puerto. Lo usan el servidor (olas_estimacion.py) y el reentrenamiento semanal (olas_reentreno.py): una sola
versión de las cuentas para los dos.

  log(ola) = w · [log(G), T/10, sen(dir), cos(dir), log(G)·T/10, puerto]         G, T, dir: altura, período y dirección de la NOAA
  razon    = ola / normal del puerto y mes
  central  = media + (razon − media) · escala     devuelve la dispersión real, que el promedio encoge en las olas altas
  alta     = razon · u90                          solo 1 de cada 10 veces la ola medida la supera
"""

import math

LIMITES = (1.15, 1.5, 2.0, 3.0)      # veces lo normal: ligero, moderado, fuerte y muy fuerte (clasificación de la DHN)
CELDAS  = {"tala2": (-4.5, -81.5), "paita": (-5.0, -81.5), "lobos": (-7.0, -80.5), "salav": (-8.5, -79.25), "chimb": (-9.0, -79.0),
           "chan": (-11.5, -77.75), "call": (-12.0, -77.5), "pisco": (-14.0, -76.5), "sjuan": (-15.5, -75.25),
           "mata": (-17.0, -72.5), "ilom2": (-17.5, -71.5)}
ZONAS   = {"norte": ("tala2", "paita", "lobos", "salav"), "centro": ("chimb", "chan", "call", "pisco", "sjuan"), "sur": ("mata", "ilom2")}


def nivel(razon):
    return sum(razon >= x for x in LIMITES)


def predecir(m, puerto, mes, g, t, dir_):
    """→ (altura en metros, razón central, razón alta)"""
    w, a, n = m["w"], math.radians(dir_), m["normal"][puerto][str(mes)]
    r = math.exp(w["lnG"] * math.log(g) + w["T"] * t / 10 + w["sen"] * math.sin(a) + w["cos"] * math.cos(a)
                 + w["lnG_T"] * math.log(g) * t / 10 + w[puerto]) / n
    c = max(0.2, m["media"] + (r - m["media"]) * m["escala"])
    return c * n, c, max(c, r * m["u90"])


def revisar(m):
    """Un modelo con números absurdos no entra: ValueError."""
    ok = lambda x, a, b: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and a <= x <= b
    if not isinstance(m, dict) or set(m) != {"version", "hasta", "pares", "w", "media", "escala", "u90", "normal"}:
        raise ValueError("campos")
    if set(m["w"]) != {"lnG", "T", "sen", "cos", "lnG_T", *CELDAS} or not all(ok(v, -5, 5) for v in m["w"].values()):
        raise ValueError("coeficientes")
    if not (ok(m["media"], 0.7, 1.3) and ok(m["escala"], 0.8, 2) and ok(m["u90"], 1, 2)):
        raise ValueError("escala")
    if set(m["normal"]) != set(CELDAS) or any(set(v) != {str(i) for i in range(1, 13)} or not all(ok(x, 0.5, 4) for x in v.values()) for v in m["normal"].values()):
        raise ValueError("normales")
    for p in CELDAS:                 # olas de 1 a 4 m del suroeste: la corrección no puede ser descabellada
        for g in (1.0, 2.0, 4.0):
            if not 0.6 * g <= predecir(m, p, 6, g, 14, 215)[0] <= 1.8 * g:
                raise ValueError(f"corrección fuera de rango en {p}")
    return m
