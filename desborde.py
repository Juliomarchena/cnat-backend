"""
desborde.py — v1.1
CNAT · ¿A qué hora podría salirse el mar en cada puerto? Junta la marea alta con la ola larga. MICROHELP © 2026

El mar se sale cuando coinciden tres cosas: marea alta, mar más alto de lo normal (El Niño) y ola larga. Por separado casi nunca basta.

  nivel   = marea calculada + lo que el mar estuvo por encima de ella en las últimas 72 horas (lo miden los mareógrafos)
  índice  = nivel sobre el máximo habitual del puerto + 0.5 · (subida de la ola en la playa − la habitual) + 0.2 · ln(agitación)     [metros]

Subida de la ola: 0.043 · raíz(1.56 · Σ altura · período²), la fórmula de Stockdon para playas tendidas, con todos los trenes de olas.
Si un mareógrafo no transmite, se usa lo que los demás puertos tienen en común: El Niño sube el mar casi igual en toda la costa.
No mide la altura del malecón de cada lugar: dice cuándo el mar llega a lo que otras veces terminó en desborde. No es un aviso
oficial, y no enciende la sirena ni manda avisos por Telegram.
"""

import math
from datetime import datetime, timedelta, timezone

from olas_costa import TRENES

LIMITES = (0.45, 0.55)               # metros: podría salirse / es probable. Son los iniciales: cada domingo aprenden del registro de desbordes
T0      = datetime(2026, 7, 1, tzinfo=timezone.utc)
HORA    = timedelta(hours=1)


def subida(q):
    """{campo de la NOAA: valor} → metros que sube la ola en una playa tendida"""
    return 0.043 * math.sqrt(1.56 * sum(q[h] * q[t] ** 2 for h, t, _ in TRENES if q.get(h) and q.get(t)))


def marea(m, puerto, t):
    """Marea calculada, en el cero del mareógrafo (metros)"""
    h = (t - T0).total_seconds() / 3600
    return m["puertos"][puerto]["z0"] + sum(a * math.cos(w * h) + b * math.sin(w * h) for w, (a, b) in zip(m["frecuencias"], m["puertos"][puerto]["ondas"]))


def revisar_marea(m):
    """Un archivo con números absurdos no entra: ValueError."""
    ok = lambda x, a, b: isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and a <= x <= b
    if not (len(m["frecuencias"]) >= 8 and all(ok(w, 0.2, 2) for w in m["frecuencias"])):
        raise ValueError("marea: frecuencias")
    for p, x in m["puertos"].items():
        if not (ok(x["z0"], 0, 10) and ok(x["maximo"], 0, 10) and ok(x["subida"], 0.05, 3) and 0.2 < x["maximo"] - x["z0"] < 1.5 and ok(x["comun"], -0.5, 0.5)
                and len(x["ondas"]) == len(m["frecuencias"]) and all(ok(v, -1.5, 1.5) for w in x["ondas"] for v in w)):
            raise ValueError(f"marea: {p}")
    return m


def sobre_marea(m, niveles, ahora):
    """[[puerto, hora, metros]] medidos → {puerto: cuánto estuvo el mar sobre la marea en las últimas 72 horas}. Con menos de 24 horas
    de un puerto, manda lo común de los demás; sin al menos tres puertos, no hay cálculo."""
    d = {}
    for p, t, v in niveles:
        t = datetime.fromisoformat(t)
        if p in m["puertos"] and timedelta(0) <= ahora - t <= timedelta(hours=73):
            d.setdefault(p, []).append(v - marea(m, p, t))
    d = {p: sum(x) / len(x) for p, x in d.items() if len(x) >= 24}
    if len(d) < 3:
        return None
    c = sorted(v - m["puertos"][p]["comun"] for p, v in d.items())
    c = (c[(len(c) - 1) // 2] + c[len(c) // 2]) / 2
    return {p: d.get(p, c + x["comun"]) for p, x in m["puertos"].items()}


def revisar_limites(l):
    if not (isinstance(l, (list, tuple)) and len(l) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in l)
            and 0.3 <= l[0] <= 0.7 and l[0] + 0.04 <= l[1] <= 0.9):
        raise ValueError("límites de desborde")
    return tuple(l)


def pronostico(m, sobre, olas, inicio, limites=LIMITES):
    """sobre: {puerto: metros}; olas: {puerto: [(subida, agitación) o None, cada 6 horas desde la 1 a. m. de inicio]}; inicio: 0 h de Lima.
    → {"dias": {puerto: [por día: [índice, nivel 0-2, hora del máximo, desde, hasta, cm sobre su marea alta habitual] o None]},
       "horas": {puerto: [índice de cada hora desde inicio, o None]}}"""
    r, horas = {}, {}
    for p, x in m["puertos"].items():
        o, dias, horas[p] = olas.get(p) or [], [], []
        for d in range(len(o) // 4):
            h = []
            for k in range(24):
                i = d * 24 + k
                a = min(max((i - 1) / 6, 0), len(o) - 1)
                u, w = o[int(a)], o[min(int(a) + 1, len(o) - 1)]
                if not u or not w:
                    break
                f = a - int(a)
                s, g = (u[j] + (w[j] - u[j]) * f for j in (0, 1))
                n = marea(m, p, inicio + i * HORA) + sobre[p] - x["maximo"]
                h.append((n + 0.5 * (s - x["subida"]) + 0.2 * math.log(max(0.2, g)), n))
            horas[p] += [round(v, 2) for v, _ in h] if len(h) == 24 else [None] * 24
            if len(h) < 24:
                dias.append(None)
                continue
            k = max(range(24), key=lambda j: h[j][0])
            v = round(h[k][0], 2)
            a = b = k
            while v >= limites[0] and a > 0 and h[a - 1][0] >= limites[0] - 0.05:
                a -= 1
            while v >= limites[0] and b < 23 and h[b + 1][0] >= limites[0] - 0.05:
                b += 1
            dias.append([v, sum(v >= l for l in limites), k, a, b, round(h[k][1] * 100)])
        r[p] = dias
    return {"dias": r, "horas": horas, "limites": list(limites)}
