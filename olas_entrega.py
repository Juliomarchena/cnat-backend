"""
olas_entrega.py — v1.0
CNAT · Recibe las filas de MFWAM que calcula GitHub Actions. MICROHELP © 2026

  GET  /api/olas/entrega → qué hay guardado (normales y último día)
  POST /api/olas/entrega → guarda lo nuevo
Solo entra el trabajo olas_copernicus.yml de la rama main de nuestro repositorio: GitHub firma un pase (OIDC) en cada corrida
y aquí se verifica la firma con sus llaves públicas, el emisor, el destinatario, el vencimiento, el repositorio, la rama y el archivo.
"""

import time
import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, List, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from jose import jwt, JWTError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from olas_comparacion import CELDAS, INICIO, NORMAL_ANIOS, ZONAS, guardar_dias, lo_que_hay

logger = logging.getLogger("cnat.olas")
router = APIRouter()

EMISOR    = "https://token.actions.githubusercontent.com"
AUDIENCIA = "cnat-backend-oleaje"
EXIGIDO   = {
    "repository":    "Juliomarchena/cnat-backend",
    "repository_id": "1212861625",      # el número no cambia aunque alguien tome un nombre liberado
    "ref":           "refs/heads/main",
    "workflow_ref":  "Juliomarchena/cnat-backend/.github/workflows/olas_copernicus.yml@refs/heads/main",
}
EVENTOS     = ("schedule", "workflow_dispatch")
MODELO      = "mfwam_cmems"
MAX_CUERPO  = 1_000_000
_llaves     = {"t": 0.0, "k": {}}
_candado    = asyncio.Lock()


async def _llave(kid):
    """Llaves públicas de GitHub: se guardan una hora; ante una desconocida se vuelve a pedir, como mucho una vez por minuto."""
    async with _candado:
        edad = time.time() - _llaves["t"]
        if edad > 3600 or (kid not in _llaves["k"] and edad > 60):
            _llaves["t"] = time.time() - 3600 + 60      # si falla, no se insiste antes de un minuto
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(f"{EMISOR}/.well-known/jwks")
                r.raise_for_status()
            _llaves.update(t=time.time(), k={k["kid"]: k for k in r.json()["keys"] if k.get("kty") == "RSA"})
        return _llaves["k"].get(kid)


async def solo_github(request: Request):
    tipo, _, token = request.headers.get("authorization", "").partition(" ")
    if tipo.lower() != "bearer" or not token or len(token) > 8000:
        raise HTTPException(401, "Falta el pase de GitHub")
    try:
        cab = jwt.get_unverified_header(token)
        if cab.get("alg") != "RS256" or not isinstance(cab.get("kid"), str):
            raise JWTError("algoritmo")
        llave = await _llave(cab["kid"])
        if not llave:
            raise JWTError("llave desconocida")
        d = jwt.decode(token, llave, algorithms=["RS256"], audience=AUDIENCIA, issuer=EMISOR,
                       options={"require_aud": True, "require_iss": True, "require_exp": True, "require_iat": True, "leeway": 30})
    except JWTError:
        raise HTTPException(401, "Pase no válido")
    except httpx.HTTPError:
        raise HTTPException(503, "No se pudieron leer las llaves de GitHub")
    if any(d.get(k) != v for k, v in EXIGIDO.items()) or d.get("event_name") not in EVENTOS:
        raise HTTPException(403, "Pase de otro origen")


Razon   = Annotated[float, Field(ge=0, le=15, allow_inf_nan=False)]
Periodo = Annotated[float, Field(gt=0, le=40, allow_inf_nan=False)]


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Normal(Base):
    station_code: str
    mes: int = Field(ge=1, le=12)
    normal_m: float = Field(gt=0.1, le=10, allow_inf_nan=False)
    n: int = Field(ge=1, le=5000)


class Dia(Base):
    zona: Literal["norte", "centro", "sur"]
    dia: date
    razones: List[Optional[Razon]] = Field(min_length=4, max_length=4)
    periodos: Optional[List[Optional[Periodo]]] = Field(default=None, min_length=4, max_length=4)
    n_puertos: int = Field(ge=1, le=5)


class Entrega(Base):
    modelo: Literal["mfwam_cmems"]
    normales: List[Normal] = Field(default=[], max_length=132)
    dias: List[Dia] = Field(min_length=1, max_length=3000)


def revisar(crudo: bytes) -> Entrega:
    try:
        e = Entrega.model_validate_json(crudo)
    except ValidationError as x:
        raise HTTPException(422, [f"{'.'.join(map(str, i['loc']))}: {i['type']}" for i in x.errors()[:5]])
    hoy = (datetime.now(timezone.utc) - timedelta(hours=5)).date()
    mal = lambda t: HTTPException(422, t)
    if any(not INICIO <= d.dia <= hoy for d in e.dias):
        raise mal("Fecha fuera del periodo")
    if any(d.n_puertos > len(ZONAS[d.zona]) or all(r is None for r in d.razones) for d in e.dias):
        raise mal("Fila sin datos o con puertos de más")
    if len({(d.zona, d.dia) for d in e.dias}) < len(e.dias) or len({(n.station_code, n.mes) for n in e.normales}) < len(e.normales):
        raise mal("Filas repetidas")
    if any(n.station_code not in CELDAS for n in e.normales):
        raise mal("Puerto desconocido")
    return e


@router.get("/api/olas/entrega", dependencies=[Depends(solo_github)], include_in_schema=False)
async def estado(request: Request):
    normal, ultimo = await lo_que_hay(request.app.state.supabase, MODELO)
    return {"normales": normal, "ultimo_dia": ultimo and ultimo.isoformat()}


@router.post("/api/olas/entrega", dependencies=[Depends(solo_github)], include_in_schema=False)
async def entregar(request: Request):
    crudo = b""
    async for parte in request.stream():
        crudo += parte
        if len(crudo) > MAX_CUERPO:
            raise HTTPException(413, "Entrega demasiado grande")
    e, sb, ahora = revisar(crudo), request.app.state.supabase, datetime.now(timezone.utc).isoformat()
    if e.normales:       # lo normal se fija una sola vez: lo que ya existe no se reemplaza
        a, b  = NORMAL_ANIOS[MODELO]
        filas = [{"modelo": MODELO, **n.model_dump(), "desde": a, "hasta": b} for n in e.normales]
        await asyncio.to_thread(lambda: sb.table("wave_model_normal")
                                .upsert(filas, on_conflict="modelo,station_code,mes", ignore_duplicates=True).execute())
    await guardar_dias(sb, [{"modelo": MODELO, **d.model_dump(mode="json"), "origen": "servidor", "resolucion": 0.001, "actualizado": ahora}
                            for d in e.dias])
    logger.info(f"🌊 MFWAM de Copernicus: {len(e.dias)} filas y {len(e.normales)} normales recibidas de GitHub")
    return {"dias": len(e.dias), "normales": len(e.normales)}
