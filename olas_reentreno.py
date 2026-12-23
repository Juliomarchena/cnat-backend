"""
olas_reentreno.py — v1.0
CNAT · Reentrenamiento semanal del pronóstico de oleaje con olas medidas por satélite. MICROHELP © 2026
Solo corre en GitHub Actions (.github/workflows/olas_reentreno.yml): usa bibliotecas que no caben en Render.

1. Baja de Copernicus Marine las olas medidas en las últimas semanas (producto WAVE_GLO_PHY_SWH_L3_NRT_014_001).
2. Las junta con lo que la NOAA había pronosticado para ese momento, con 0, 1, 3 y 5 días de anticipación.
3. Las suma a pares.csv.gz (rama datos-olas) y entrena un modelo nuevo.
4. El modelo nuevo reemplaza al vigente solo si, entrenado sin las últimas 8 semanas, las pronostica al menos igual de bien.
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
                filas += [(l, p, t, *v) for p, v in r[1].items() if None not in v]
    return pd.DataFrame(filas, columns=["l", "p", "t", "G", "T", "A"]).drop_duplicates(["l", "p", "t"])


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


def main(carpeta):
    hoy    = datetime.now(timezone.utc).date()
    pares  = pd.read_csv(f"{carpeta}/pares.csv.gz", parse_dates=["v", "t"])
    vig    = revisar(json.load(open(f"{carpeta}/modelo.json", encoding="utf-8")))
    normal = json.load(open(f"{carpeta}/normal_noaa.json", encoding="utf-8"))
    ultimo = pares.v.max()
    desde  = max((ultimo - pd.Timedelta(days=3)).date(), hoy - timedelta(days=60))
    o = pasadas(bajar_satelites(desde, hoy))
    print("pasadas nuevas o repetidas:", len(o))
    nuevos = o.merge(asyncio.run(bajar_noaa(desde, hoy)), on=["p", "t"])[COLS]
    todo   = pd.concat([pares, nuevos]).drop_duplicates(["sat", "p", "v", "l"]).sort_values(["t", "sat", "p", "l"]).reset_index(drop=True)
    semana = medir(vig, todo[todo.v > ultimo])       # lo que el modelo vigente no había visto: su acierto real
    if len(todo) - len(pares) < 100:
        print(f"Solo {len(todo) - len(pares)} pares nuevos: no alcanza para reentrenar; sigue el modelo vigente")
        return entregar(vig, {"semana": semana}, True)
    m, gana, med = decidir(todo, vig, normal, hoy)
    med["semana"] = semana
    print(json.dumps({"nuevos": len(todo) - len(pares), "gana": gana, **med}, ensure_ascii=False))
    todo.to_csv(f"{carpeta}/pares.csv.gz", index=False)
    if gana:
        json.dump(m, open(f"{carpeta}/modelo.json", "w", encoding="utf-8"), indent=1)
    with open(f"{carpeta}/historial.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"fecha": str(hoy), "version": m["version"], "gana": gana, **med}) + "\n")
    entregar(m if gana else vig, med, True)


def entregar(m, med, activo):
    """Se identifica con el pase firmado de GitHub: sin claves guardadas"""
    import httpx
    if not os.getenv("BACKEND_URL"):
        return print("sin BACKEND_URL: no se entrega")
    t = httpx.get(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=cnat-backend-modelo",
                  headers={"Authorization": f"Bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"}, timeout=30).json()["value"]
    r = httpx.post(os.environ["BACKEND_URL"] + "/api/olas/modelo", json={"modelo": m, "medidas": med, "activo": activo},
                   headers={"Authorization": f"Bearer {t}"}, timeout=90)
    print("entrega:", r.status_code, r.text[:200])
    r.raise_for_status()


if __name__ == "__main__":
    main(sys.argv[1])
