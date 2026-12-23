"""
olas_trabajo.py — v1.0
CNAT · Trabajo de GitHub Actions: lee MFWAM en Copernicus Marine y entrega las filas al backend. MICROHELP © 2026

No usa llaves de Supabase: se identifica ante el backend con el pase firmado que GitHub da a cada corrida (OIDC), que vence en minutos.
De un error de Copernicus solo se informa su tipo, porque sus direcciones llevan el nombre de usuario.
"""

import os
import sys
import asyncio
from datetime import date

import httpx

from olas_comparacion import CELDAS, calcular
from olas_copernicus import leer

MODELO, AUDIENCIA = "mfwam_cmems", "cnat-backend-oleaje"


def pase():
    r = httpx.get(httpx.URL(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]).copy_merge_params({"audience": AUDIENCIA}),
                  headers={"Authorization": f"bearer {os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']}"}, timeout=30)
    r.raise_for_status()
    return r.json()["value"]


async def pedir(metodo, url, **k):
    """Pide un pase nuevo en cada intento; reintenta solo si el servidor no responde o está ocupado."""
    for i in range(4):
        try:
            async with httpx.AsyncClient(timeout=120) as c:
                r = await c.request(metodo, url, headers={"Authorization": f"Bearer {pase()}"}, **k)
            if r.status_code < 500 and r.status_code != 429:
                if r.status_code >= 400:
                    sys.exit(f"El backend rechazó la entrega: {r.status_code} {r.text[:300]}")
                return r.json()
            motivo = r.status_code
        except httpx.HTTPError as e:
            motivo = type(e).__name__
        print(f"Intento {i + 1}: {motivo}")
        await asyncio.sleep(20 * (i + 1))
    sys.exit("El backend no respondió")


async def leer_copernicus(desde, hasta, puertos):
    try:
        d = await asyncio.to_thread(leer, {p: CELDAS[p] for p in puertos}, desde.isoformat(), hasta.isoformat())
    except Exception as e:
        sys.exit(f"Copernicus: {type(e).__name__}")
    if len(d) < len(puertos):
        sys.exit(f"Copernicus: sin celda de mar para {sorted(set(puertos) - set(d))}")
    return d


async def main():
    url = os.environ["BACKEND_URL"].rstrip("/") + "/api/olas/entrega"
    hay = await pedir("GET", url)
    normal = {p: {int(m): v for m, v in n.items()} for p, n in hay["normales"].items()}
    nuevas, filas = await calcular(MODELO, leer_copernicus, normal, date.fromisoformat(hay["ultimo_dia"]) if hay["ultimo_dia"] else None)
    limpia = lambda x, campos: {c: x[c] for c in campos if c in x}
    r = await pedir("POST", url, json={"modelo": MODELO,
        "normales": [limpia(x, ("station_code", "mes", "normal_m", "n")) for x in nuevas],
        "dias": [limpia(x, ("zona", "dia", "razones", "periodos", "n_puertos")) for x in filas]})
    print(f"Entregado: {r}")


if __name__ == "__main__":
    asyncio.run(main())
