"""
olas_reentreno.py — v1.2
CNAT · Reentrenamiento semanal del pronóstico de oleaje con olas medidas por satélite. MICROHELP © 2026
Solo corre en GitHub Actions (.github/workflows/olas_reentreno.yml): usa bibliotecas que no caben en Render.

1. Baja de Copernicus Marine las olas medidas en las últimas semanas (producto WAVE_GLO_PHY_SWH_L3_NRT_014_001).
2. Las junta con lo que la NOAA había pronosticado para ese momento, con 0, 1, 3 y 5 días de anticipación.
3. Las suma a pares.csv.gz (rama datos-olas) y entrena un modelo nuevo.
4. Hace lo mismo con la agitación en la costa que midieron los mareógrafos (costa.csv.gz; se la pide al servidor).
5. Cada modelo nuevo reemplaza al vigente solo si, entrenado sin las últimas 8 semanas, las pronostica al menos igual de bien.
"""

import asyncio
import json
import os
import shutil
import sys
import glob
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from desborde import revisar_limites
from olas_costa import LIMITES as LIM_COSTA, NORTE, PUERTOS as PUERTOS_COSTA, RASGOS, agitacion, revisar_costa, trenes
from olas_modelo import CELDAS, ZONAS, predecir, revisar

PUERTOS, PLAZOS, COLS = list(CELDAS), (0, 1, 3, 5), ["sat", "p", "v", "t", "l", "H", "G", "T", "A"]
PRODUCTO, RADIO_KM = "WAVE_GLO_PHY_SWH_L3_NRT_014_001", 100


# ─── Datos ───

def pasadas(s):
    """Mediciones sueltas (sat, s, la, lo, H) → una por satélite, puerto y pasada: la mediana de 5 o más puntos a menos de 100 km"""
    s = s[(s.H > .2) & (s.H < 12)].copy()
    d = np.stack([np.hypot((s.la.values - a) * 111, (s.lo.values - b) * 111 * np.cos(np.radians(a))) for a, b in CELDAS.values()], 1)
    s["p"], s["km"] = [PUERTOS[i] for i in d.argmin(1)], d.min(1)
    s = s[s.km <= RADIO_KM]
    s["v"] = pd.to_datetime(s.s, unit="s")
    o = s.groupby(["sat", "p", s.s // 600]).agg(H=("H", "median"), n=("H", "size"), v=("v", "median")).reset_index()
    o = o[o.n >= 5]
    o["v"] = o.v.dt.floor("s")
    o["t"] = (o.v - pd.Timedelta(hours=5)).dt.floor("6h")          # tramo de 6 horas de Lima
    return o[["sat", "p", "v", "t", "H"]]


def bajar_satelites(desde, hasta):
    import copernicusmarine as cm
    import xarray as xr
    ids = [x.dataset_id for p in cm.describe(product_id=PRODUCTO, disable_progress_bar=True).products for x in p.datasets if x.dataset_id.endswith("-l3_PT1S")]
    meses, sueltas = sorted({(d.year, d.month) for d in pd.date_range(desde, hasta)}), []
    for i in ids:
        sat = i.split("_nrt_")[1].split("-")[0]
        for a, m in meses:
            shutil.rmtree("sat", ignore_errors=True)
            try:
                cm.get(dataset_id=i, filter=f"*/{a}/{m:02d}/*", output_directory="sat", no_directories=True, disable_progress_bar=True)
            except Exception as e:             # satélite sin datos ese mes
                print(sat, a, m, repr(e)[:100])
                continue
            for f in glob.glob("sat/*.nc"):
                with xr.open_dataset(f) as x:
                    la, lo = x["latitude"].values, (x["longitude"].values + 180) % 360 - 180
                    k = (la > -19.5) & (la < -3) & (lo > -87) & (lo < -70)
                    if k.any():
                        sueltas.append(pd.DataFrame({"sat": sat, "s": x["time"].values[k].astype("datetime64[s]").astype("int64"),
                                                     "la": la[k], "lo": lo[k], "H": x["VAVH"].values[k].astype(float)}))
    shutil.rmtree("sat", ignore_errors=True)
    s = pd.concat(sueltas) if sueltas else pd.DataFrame(columns=["sat", "s", "la", "lo", "H"])
    return s[(s.s >= pd.Timestamp(desde).timestamp()) & (s.s < (pd.Timestamp(hasta) + pd.Timedelta(days=1)).timestamp())].dropna()


async def bajar_noaa(desde, hasta):
    """Lo que la NOAA pronosticó en la corrida de las 0 h UTC, 0, 1, 3 y 5 días antes"""
    import httpx
    from olas_estimacion import leer_hora
    sem, filas = asyncio.Semaphore(8), []
    async with httpx.AsyncClient(timeout=90) as c:
        async def uno(dia, l, f):
            async with sem:
                for i in range(3):
                    try:
                        return l, await leer_hora(c, dia, f)
                    except Exception as e:
                        if i == 2:
                            print("NOAA", dia, f, repr(e)[:80])
                        await asyncio.sleep(3)
                return l, None
        tareas = []
        for d in pd.date_range(pd.Timestamp(desde) - pd.Timedelta(days=7), hasta):
            dia = d.to_pydatetime().replace(tzinfo=timezone.utc)
            tareas += [uno(dia, 0, f) for f in (0, 6, 12, 18)] + [uno(dia, l, 24 * l + h) for l in PLAZOS[1:] for h in (6, 12, 18, 24)]
        for l, r in await asyncio.gather(*tareas):
            if r:
                t = (pd.Timestamp(r[0]).tz_localize(None) - pd.Timedelta(hours=5)).floor("6h")
                filas += [(l, p, t, *(v.get(c) for c in ("HTSGW", "PERPW", "DIRPW")), *trenes(v)) for p, v in r[1].items()]
    return con_larga(pd.DataFrame(filas, columns=["l", "p", "t", "G", "T", "A", "H0", "H2", "H4", "N4"]).drop_duplicates(["l", "p", "t"]))


def con_larga(d):
    """W4: la ola larga del noroeste vista en el norte, la mayor de las últimas 24 horas (la misma cuenta que olas_costa.rasgos)"""
    n = d[d.p.isin(NORTE)].groupby(["l", "t"]).N4.max().unstack("l").asfreq("6h").rolling(4, min_periods=1).max()
    n = n.stack().rename("W4").reset_index()
    return d.merge(n, on=["l", "t"], how="left").fillna({"W4": 0}).drop(columns="N4")


# ─── Entrenamiento ───

def variables(x):
    a, g = np.radians(x.A.values), np.log(x.G.values)
    return np.column_stack([g, x["T"].values / 10, np.sin(a), np.cos(a), g * x["T"].values / 10] + [(x.p.values == p).astype(float) for p in PUERTOS])


def entrenar(d, normal_noaa, version):
    k = (d.H / d.G)[d.l == 0].groupby(d.p[d.l == 0]).median()
    normal = {p: {m: round(v * float(k[p]), 3) for m, v in normal_noaa[p].items()} for p in PUERTOS}
    a, y = variables(d), np.log(d.H.values)
    w = np.linalg.solve(a.T @ a + 3 * np.eye(a.shape[1]), a.T @ y)
    n = np.array([normal[p][str(m)] for p, m in zip(d.p, d.t.dt.month)])
    pr, re = np.exp(a @ w) / n, d.H.values / n
    return revisar({"version": version, "hasta": str(d.t.max().date()), "pares": int((d.l == 0).sum()),
                    "w": {c: round(float(v), 5) for c, v in zip(["lnG", "T", "sen", "cos", "lnG_T"] + PUERTOS, w)},
                    "media": round(float(pr.mean()), 4), "escala": round(float(re.std() / pr.std()), 4),
                    "u90": round(float(np.exp(np.quantile(np.log(re / pr), .9))), 4), "normal": normal})


def medir(m, d, plazo=5):
    """Con 5 días de anticipación, frente a la ola medida; por zona y tramo, como la pantalla"""
    x = d[d.l == plazo].copy()
    if not len(x):
        return None
    r = np.array([predecir(m, p, t.month, g, T, A) for p, t, g, T, A in zip(x.p, x.t, x.G, x["T"], x.A)])
    x["h"], x["c"], x["top"] = r.T
    x["re"], x["z"] = x.H / (x.h / x.c), x.p.map({p: z for z, ps in ZONAS.items() for p in ps})
    z = x.groupby(["z", "t"])[["c", "top", "re"]].median()
    n = lambda v: np.digitize(v, (1.15, 1.5, 2.0, 3.0))
    a, b, c = n(z.re), n(z.c), np.maximum(n(z.c), n(z.top))
    return {"error_cm": round(float((x.h - x.H).abs().mean() * 100), 1), "acierta": round(float((a == b).mean()), 3), "tramos": int(len(z)),
            "fuertes": int((a >= 2).sum()), "fuertes_vistos": int(((a >= 2) & (c >= 2)).sum()), "marcados": int((c >= 2).sum())}


def decidir(pares, vigente, normal_noaa, hoy):
    corte = pares.t.max() - pd.Timedelta(weeks=8)
    prueba, antes = pares[pares.t > corte], pares[pares.t <= corte - pd.Timedelta(days=7)]
    aspirante = medir(entrenar(antes, normal_noaa, "prueba"), prueba)
    actual    = medir(vigente, prueba)       # con ventaja: ya vio parte de estas semanas; por eso el 2 % de tolerancia
    gana  = aspirante["error_cm"] <= actual["error_cm"] * 1.02 and aspirante["acierta"] >= actual["acierta"] - 0.02
    return entrenar(pares, normal_noaa, f"{hoy:%Y.%m.%d}"), gana, {"aspirante": aspirante, "vigente": actual}


# ─── Agitación en la costa ───

def _ajuste(q, cols, freno=.03):
    """agitación² = base + Σ c·rasgo, con c ≥ 0 y error relativo → (coeficientes, 0.5·log de lo estimado)"""
    from scipy.optimize import nnls
    y = (q.hf / q.habitual).values ** 2
    a = np.column_stack([np.ones(len(q)), q[list(cols)].values])
    s = np.abs(a).mean(0)
    s[s == 0] = 1
    n = np.sqrt(len(q))
    b = nnls(np.vstack([(a / s) / y[:, None] / n, np.eye(a.shape[1]) * freno]), np.r_[np.ones(len(q)) / n, np.zeros(a.shape[1])])[0] / s
    b = [round(float(c), 5) for c in b]
    return b, .5 * np.log(np.maximum(1e-6, a @ np.array(b)))


def entrenar_costa(d, version):
    d = d.copy()
    habitual = d[d.l == 0].groupby("p").hf.median()
    d["habitual"] = d.p.map(habitual)
    puertos, x, y = {}, {"base": [], "larga": []}, []
    for p, q in d.groupby("p"):
        re = np.log((q.hf / q.habitual).values)
        puertos[p] = {"centro": round(float(re.mean()), 4), "habitual_cm": round(float(habitual[p]), 2)}
        y.append(re - re.mean())
        for a, cols in (("base", RASGOS[:3]), ("larga", RASGOS)):
            b, v = _ajuste(q, cols)
            puertos[p].update({a: b, "media_" + a: round(float(v.mean()), 4)})
            x[a].append(v - v.mean())
    sd = np.concatenate(y).std()
    return revisar_costa({"version": version, "hasta": str(d.t.max().date()), "tramos": int((d.l == 0).sum()), "puertos": puertos,
                          **{"escala_" + a: round(float(sd / np.concatenate(v).std()), 4) for a, v in x.items()}}), habitual


def medir_costa(m, d, habitual, plazo=5):
    x = d[d.l == plazo].copy()
    if not len(x):
        return None
    x["pr"] = [agitacion(m, p, v) for p, v in zip(x.p, x[list(RASGOS)].values.tolist())]
    x["re"] = x.hf / x.p.map(habitual)
    cuenta  = lambda q: {"tramos": int(len(q)), "agitados": int((q.re >= 1.5).sum()), "agitados_vistos": int(((q.re >= 1.5) & (q.pr >= 1.3)).sum()),
                         "marcados": int((q.pr >= 1.3).sum()), "marcados_ciertos": int(((q.pr >= 1.3) & (q.re >= 1.3)).sum())}
    return {"error": round(float(np.abs(np.log(x.pr / x.re)).mean()), 3), **cuenta(x),
            "ola_larga": cuenta(x[(x.W4 > .45) & x.p.isin(["paita", "call", "pisco"])])}


def decidir_costa(d, vigente, hoy):
    """Con datos nuevos la misma receta debe acertar igual o mejor en las últimas 8 semanas; si empeora, los datos vienen mal y no entra.
    «sin_verlas» es la medida honesta: entrenado sin esas semanas."""
    corte  = d.t.max() - pd.Timedelta(weeks=8)
    prueba = d[d.t > corte]
    m0, hab0 = entrenar_costa(d[d.t <= corte - pd.Timedelta(days=7)], "prueba")
    m, hab   = entrenar_costa(d, f"{hoy:%Y.%m.%d}")
    nuevo, actual = medir_costa(m, prueba, hab), medir_costa(vigente, prueba, hab)
    return m, nuevo["error"] <= actual["error"] * 1.02, {"nuevo": nuevo, "vigente": actual, "sin_verlas": medir_costa(m0, prueba, hab0)}


def pase():
    """Pase firmado de GitHub para identificarse ante el servidor: sin claves guardadas"""
    import httpx
    t = httpx.get(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=cnat-backend-modelo",
                  headers={"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"}, timeout=30).json()["value"]
    return {"Authorization": f"Bearer {t}"}


def costa_nueva(noaa, desde):
    """Lo que midieron los mareógrafos, junto a lo que la NOAA había pronosticado"""
    import httpx
    if not os.getenv("BACKEND_URL"):
        return pd.DataFrame(columns=["l", "p", "t", "hf", *RASGOS])
    r = httpx.get(os.environ["BACKEND_URL"] + "/api/olas/costa", params={"desde": str(desde)}, headers=pase(), timeout=120)
    r.raise_for_status()
    m = pd.DataFrame(r.json(), columns=["p", "t", "hf", "horas"])
    m["t"] = pd.to_datetime(m.t)
    return m[(m.horas >= 2) & m.p.isin(PUERTOS_COSTA)].merge(noaa, on=["p", "t"])[["l", "p", "t", "hf", *RASGOS]]


# ─── Límites de «¿Podría salirse el mar?» ───

RIESGO = (0.10, 0.20)          # amarillo: ese día el riesgo llega a 1 de cada 10; rojo: a 1 de cada 5 (y de ahí sube)


def aprender_limites(h, registro, vigentes):
    """h: pronóstico de tres días antes [p, dia, s]; registro: [[puerto, desde, hasta]]. Curva logística: qué tan seguido se salió el mar con
    cada índice. Solo cuentan los puertos con algún desborde registrado: en los demás no se sabe si no pasó o si nadie lo anotó.
    Se mueven como mucho 3 cm por semana, y solo si no dejan de ver un desborde que hoy se ve ni marcan muchos más días."""
    from scipy.optimize import minimize
    ps = {p for p, _, _ in registro}
    d  = h[h.p.isin(ps)].reset_index(drop=True)
    d["ep"] = -1
    for i, (p, a, b) in enumerate(registro):
        d.loc[(d.p == p) & (d.dia >= pd.Timestamp(a)) & (d.dia <= pd.Timestamp(b)), "ep"] = i
    y = (d.ep >= 0).astype(float).values
    n = d[d.ep >= 0].ep.nunique()
    if n < 6:
        return vigentes, {"episodios": int(n), "motivo": "pocos desbordes registrados"}
    x = d.s.values - 0.5
    b = minimize(lambda b: (np.logaddexp(0, b[0] + b[1] * x) - y * (b[0] + b[1] * x)).sum() + 0.5 * ((b[1] - 15) / 8) ** 2, [-1.0, 10.0]).x
    mov = lambda v, a: round(float(min(a + 0.03, max(a - 0.03, v))), 3)
    nuevos = [mov(0.5 + (float(np.log(q / (1 - q))) - b[0]) / b[1], a) for q, a in zip(RIESGO, vigentes)]
    nuevos[1] = max(nuevos[1], round(nuevos[0] + 0.05, 3))
    cuenta = lambda l: {"dias_amarillo": int((d.s >= l[0]).sum()), "dias_rojo": int((d.s >= l[1]).sum()),
                        "episodios_vistos": int(d[(d.ep >= 0) & (d.s >= l[0])].ep.nunique()), "rojo_ciertos": int(((d.s >= l[1]) & (y > 0)).sum())}
    antes, desp = cuenta(vigentes), cuenta(nuevos)
    gana = desp["episodios_vistos"] >= antes["episodios_vistos"] and desp["dias_amarillo"] <= 1.15 * antes["dias_amarillo"] + 1
    return (revisar_limites(nuevos) if gana else vigentes), {"episodios": int(n), "gana": bool(gana), "antes": antes, "nuevos": desp, "limites_nuevos": nuevos}


def salida_nueva(desde):
    import httpx
    r = httpx.get(os.environ["BACKEND_URL"] + "/api/olas/desbordes", params={"desde": desde.isoformat()}, headers=pase(), timeout=90)
    r.raise_for_status()
    j = r.json()
    return j["registro"], pd.DataFrame(j["pronosticos"], columns=["p", "dia", "s"]).astype({"s": float}).assign(dia=lambda x: pd.to_datetime(x.dia))


def main(carpeta):
    hoy    = datetime.now(timezone.utc).date()
    pares  = pd.read_csv(f"{carpeta}/pares.csv.gz", parse_dates=["v", "t"])
    vig    = revisar(json.load(open(f"{carpeta}/modelo.json", encoding="utf-8")))
    normal = json.load(open(f"{carpeta}/normal_noaa.json", encoding="utf-8"))
    ultimo = pares.v.max()
    desde  = max((ultimo - pd.Timedelta(days=3)).date(), hoy - timedelta(days=60))
    o = pasadas(bajar_satelites(desde, hoy))
    print("pasadas nuevas o repetidas:", len(o))
    noaa   = asyncio.run(bajar_noaa(desde, hoy))
    nuevos = o.merge(noaa.dropna(subset=["G", "T", "A"]), on=["p", "t"])[COLS]
    todo   = pd.concat([pares, nuevos]).drop_duplicates(["sat", "p", "v", "l"]).sort_values(["t", "sat", "p", "l"]).reset_index(drop=True)
    med    = {"semana": medir(vig, todo[todo.v > ultimo])}       # lo que el modelo vigente no había visto: su acierto real
    usar, fila = vig, {"fecha": str(hoy), "nuevos": len(todo) - len(pares)}
    if fila["nuevos"] >= 100:
        m, fila["gana"], x = decidir(todo, vig, normal, hoy)
        med.update(x)
        if fila["gana"]:
            usar = m
        todo.to_csv(f"{carpeta}/pares.csv.gz", index=False)
    # la costa: si algo falla aquí, la altura se entrega igual
    costa = revisar_costa(json.load(open(f"{carpeta}/modelo_costa.json", encoding="utf-8")))
    try:
        c0  = pd.read_csv(f"{carpeta}/costa.csv.gz", parse_dates=["t"])
        c1  = pd.concat([costa_nueva(noaa, desde), c0]).drop_duplicates(["l", "p", "t"]).sort_values(["t", "p", "l"]).reset_index(drop=True)
        fila["nuevos_costa"] = len(c1) - len(c0)
        med["costa_semana"]  = medir_costa(costa, c1[c1.t > c0.t.max()], c0[c0.l == 0].groupby("p").hf.median())
        if fila["nuevos_costa"] >= 200:
            m, fila["gana_costa"], med["costa"] = decidir_costa(c1, costa, hoy)
            if fila["gana_costa"]:
                costa = m
            c1.to_csv(f"{carpeta}/costa.csv.gz", index=False)
    except Exception as e:
        fila["error_costa"] = repr(e)[:200]
    # los límites del aviso de desborde: si falla, se entregan los que ya estaban
    limites = revisar_limites(json.load(open(f"{carpeta}/limites.json", encoding="utf-8")))
    try:
        registro, s1 = salida_nueva(desde)
        s0 = pd.read_csv(f"{carpeta}/salida.csv.gz", parse_dates=["dia"])
        s1 = pd.concat([s1[s1.dia < pd.Timestamp(hoy)], s0]).drop_duplicates(["p", "dia"]).sort_values(["dia", "p"]).reset_index(drop=True)
        limites, med["desborde"] = aprender_limites(s1, registro, limites)
        s1.to_csv(f"{carpeta}/salida.csv.gz", index=False)
        json.dump(list(limites), open(f"{carpeta}/limites.json", "w", encoding="utf-8"))
    except Exception as e:
        fila["error_desborde"] = repr(e)[:200]
    print(json.dumps({**fila, **med}, ensure_ascii=False))
    for n, m in (("modelo", usar), ("modelo_costa", costa)):
        json.dump(m, open(f"{carpeta}/{n}.json", "w", encoding="utf-8"), indent=1)
    with open(f"{carpeta}/historial.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({**fila, "version": usar["version"], "costa_version": costa["version"], **med}) + "\n")
    entregar(usar, costa, med, limites)


def entregar(m, costa, med, limites):
    import httpx
    if not os.getenv("BACKEND_URL"):
        return print("sin BACKEND_URL: no se entrega")
    r = httpx.post(os.environ["BACKEND_URL"] + "/api/olas/modelo", json={"modelo": m, "costa": costa, "medidas": med, "activo": True, "limites": list(limites)}, headers=pase(), timeout=90)
    print("entrega:", r.status_code, r.text[:200])
    r.raise_for_status()


if __name__ == "__main__":
    main(sys.argv[1])
