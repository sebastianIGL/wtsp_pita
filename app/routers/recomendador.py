"""«Encuentra tu proyecto»: el recomendador público de proyectos (ver ``app/services/recomendador.py``). Sin sesión; con límite de consultas por IP. No se guarda nada que identifique a la persona."""
import json
import logging

from fastapi import APIRouter, Request, Response

from app.core.errors import mensaje_publico
from app.core.rate_limit import _rate_limit_ok, ip_cliente
from app.services import geografia as geo
from app.services import recomendador as rc

logger = logging.getLogger("wtsp_pita")

router = APIRouter()
_SIN_CACHE = {"Cache-Control": "no-store"}


@router.get("/api/recomendador/geografia")
async def api_recomendador_geografia():
    """Las regiones con sus comunas, para el formulario de la página."""
    return Response(content=json.dumps({"regiones": geo.lista_para_la_pagina()}, ensure_ascii=False), media_type="application/json", headers={"Cache-Control": "public, max-age=3600"})


@router.post("/api/recomendador")
async def api_recomendar(request: Request):
    if not _rate_limit_ok(f"recomendador:{ip_cliente(request)}", max_req=20, window=60):
        return Response(content="Demasiadas consultas, intenta en un minuto", status_code=429, media_type="text/plain", headers=_SIN_CACHE)
    try:
        cuerpo = await request.json()
    except Exception:
        return Response(content="No entendimos tus respuestas. Revisa el formulario e intenta de nuevo.", status_code=400, media_type="text/plain", headers=_SIN_CACHE)
    try:
        resultado = await rc.consultar(cuerpo)
    except ValueError as e:                                              # lo que la persona escribió no sirve: el mensaje es para ella
        return Response(content=str(e), status_code=400, media_type="text/plain", headers=_SIN_CACHE)
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_recomendar"), status_code=503, media_type="text/plain", headers={**_SIN_CACHE, "Retry-After": "60"})
    return Response(content=json.dumps(resultado, ensure_ascii=False), media_type="application/json", headers=_SIN_CACHE)


@router.post("/api/recomendador/interes")
async def api_recomendador_interes(request: Request):
    """La persona abrió un proyecto desde su recomendación (para saber cuáles le sirven). Siempre responde 204: es solo una anotación."""
    if _rate_limit_ok(f"recomendador_interes:{ip_cliente(request)}", max_req=60, window=60):
        try:
            cuerpo = await request.json()
            if isinstance(cuerpo, dict) and rc.id_valido(cuerpo.get("id")) and isinstance(cuerpo.get("slug"), str) and 0 < len(cuerpo["slug"]) <= 120:
                await rc.guardar_interes(cuerpo["id"], cuerpo["slug"])
        except Exception:
            pass
    return Response(status_code=204, headers=_SIN_CACHE)
