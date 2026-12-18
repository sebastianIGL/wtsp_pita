"""Clientes más interesados (panel de administración): ``GET /api/clientes-interesados``. Solo owner y administradores. La lógica está en ``app/services/clientes_interesados.py``."""
from fastapi import APIRouter, Request, Response

from app.clients.supabase_auth import _get_usuario_actual
from app.core.errors import AppError, mensaje_publico
from app.core.permisos import _solo_admin
from app.services import clientes_interesados

router = APIRouter()


@router.get("/api/clientes-interesados")
async def api_clientes_interesados(request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content="Solo el owner y los administradores ven esta sección.", status_code=403, media_type="text/plain")
    try:
        return await clientes_interesados.resumen()
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_clientes_interesados"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")
