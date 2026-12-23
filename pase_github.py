"""
pase_github.py — v1.0
CNAT · Deja entrar solo a un trabajo concreto de GitHub Actions de nuestro repositorio. MICROHELP © 2026
GitHub firma un pase (OIDC, OpenID Connect: identidad verificable) en cada corrida; aquí se comprueban la firma con sus llaves
públicas, el emisor, el destinatario, el vencimiento, el repositorio, la rama main y el archivo del trabajo. No hay claves guardadas.
"""

import time
import asyncio

import httpx
from fastapi import HTTPException, Request
from jose import jwt, JWTError

EMISOR   = "https://token.actions.githubusercontent.com"
REPO     = "Juliomarchena/cnat-backend"
REPO_ID  = "1212861625"              # el número no cambia aunque alguien tome un nombre liberado
_llaves  = {"t": 0.0, "k": {}}
_candado = asyncio.Lock()


async def _llave(kid):
    """Se guardan una hora; ante una desconocida se vuelve a pedir, como mucho una vez por minuto."""
    async with _candado:
        edad = time.time() - _llaves["t"]
        if edad > 3600 or (kid not in _llaves["k"] and edad > 60):
            _llaves["t"] = time.time() - 3600 + 60
            async with httpx.AsyncClient(timeout=15) as c:
                r = await c.get(f"{EMISOR}/.well-known/jwks")
                r.raise_for_status()
            _llaves.update(t=time.time(), k={k["kid"]: k for k in r.json()["keys"] if k.get("kty") == "RSA"})
        return _llaves["k"].get(kid)


def solo_github(audiencia, archivo):
    exigido = {"repository": REPO, "repository_id": REPO_ID, "ref": "refs/heads/main",
               "workflow_ref": f"{REPO}/.github/workflows/{archivo}@refs/heads/main"}

    async def revisar_pase(request: Request):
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
            d = jwt.decode(token, llave, algorithms=["RS256"], audience=audiencia, issuer=EMISOR,
                           options={"require_aud": True, "require_iss": True, "require_exp": True, "require_iat": True, "leeway": 30})
        except JWTError:
            raise HTTPException(401, "Pase no válido")
        except httpx.HTTPError:
            raise HTTPException(503, "No se pudieron leer las llaves de GitHub")
        if any(d.get(k) != v for k, v in exigido.items()) or d.get("event_name") not in ("schedule", "workflow_dispatch"):
            raise HTTPException(403, "Pase de otro origen")
    return revisar_pase
