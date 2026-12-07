"""Calculadora de comisiones: ``GET /api/comisiones/planes`` entrega los planes de comisión (ticket, porcentaje, bonos) que aplican a los proyectos que la persona puede ver.
Cualquier persona con sesión; un ejecutivo solo ve los planes de sus proyectos. La lógica está en ``app/services/comisiones.py``.

``/api/comisiones/vendedores`` (comisiones ganadas y proyectadas por vendedor, y la comisión de cada proyecto) es solo de owner y administradores: ``app/services/comisiones_vendedores.py``."""
from fastapi import APIRouter, Request, Response

from app.clients.supabase_auth import _get_usuario_actual
from app.core.errors import AppError, mensaje_publico
from app.core.permisos import _solo_admin
from app.services import comisiones, comisiones_vendedores

router = APIRouter()


@router.get("/api/comisiones/planes")
async def api_planes_comision(request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    try:
        return await comisiones.planes_para(perfil)
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_planes_comision"), status_code=500, media_type="text/plain")


_SOLO_ADMIN = "Solo el owner y los administradores ven las comisiones de los vendedores."


@router.get("/api/comisiones/vendedores")
async def api_comisiones_vendedores(request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content=_SOLO_ADMIN, status_code=403, media_type="text/plain")
    try:
        return await comisiones_vendedores.resumen(request.query_params.get("mes") or None)
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_comisiones_vendedores"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")


@router.put("/api/comisiones/vendedores/proyectos/{proyecto_id}")
async def api_guardar_comision_proyecto(proyecto_id: str, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content=_SOLO_ADMIN, status_code=403, media_type="text/plain")
    try:
        cuerpo = await request.json()
    except ValueError:
        return Response(content="No se pudo leer la solicitud.", status_code=400, media_type="text/plain")
    try:
        return await comisiones_vendedores.guardar(proyecto_id, cuerpo, perfil.get("nombre"))
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_guardar_comision_proyecto"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")


@router.put("/api/comisiones/vendedores/ventas/{cliente_id}")
async def api_confirmar_venta(cliente_id: int, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content=_SOLO_ADMIN, status_code=403, media_type="text/plain")
    try:
        cuerpo = await request.json()
    except ValueError:
        return Response(content="No se pudo leer la solicitud.", status_code=400, media_type="text/plain")
    try:
        return await comisiones_vendedores.confirmar_venta(cliente_id, cuerpo, perfil.get("nombre"))
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_confirmar_venta"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")
