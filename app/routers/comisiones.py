"""Calculadora de comisiones: ``GET /api/comisiones/planes`` entrega los planes de comisión (ticket, porcentaje, bonos) que aplican a los proyectos que la persona puede ver.
Cualquier persona con sesión; un ejecutivo solo ve los planes de sus proyectos. La lógica está en ``app/services/comisiones.py``.

``/api/comisiones/vendedores`` (comisiones ganadas y proyectadas por vendedor, y la comisión de cada proyecto) es solo de owner y administradores: ``app/services/comisiones_vendedores.py``."""
import logging
import re
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request, Response

from app.clients.gmail import _gmail_send
from app.clients.supabase_auth import _get_usuario_actual
from app.core.config import get_settings
from app.core.errors import AppError, mensaje_publico
from app.core.permisos import _solo_admin
from app.services import comisiones, comisiones_documento, comisiones_excel, comisiones_vendedores
from app.services import uf as servicio_uf

logger = logging.getLogger("wtsp_pita")
router = APIRouter()
_CORREO = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+$")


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


async def _uf_del_dia():
    try:
        hoy_uf = await servicio_uf.uf_del_dia()
        return {"valor": hoy_uf[0], "fecha": hoy_uf[1].isoformat()} if hoy_uf else None
    except Exception:
        logger.warning("Comisiones | no se pudo leer la UF del día: el documento sale solo en UF")
        return None


async def _documento(usuario_id: str, mes, perfil):
    return await comisiones_documento.armar(usuario_id, mes or None, await _uf_del_dia(), datetime.now(ZoneInfo("America/Santiago")).date(), perfil.get("nombre"))


@router.get("/api/comisiones/vendedores/{usuario_id}/documento")
async def api_documento_comisiones(usuario_id: str, request: Request):
    """El PDF de las comisiones de un vendedor (``?mes=AAAA-MM`` o todas las ventas confirmadas)."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content=_SOLO_ADMIN, status_code=403, media_type="text/plain")
    try:
        doc = await _documento(usuario_id, request.query_params.get("mes"), perfil)
        return Response(content=comisiones_documento.generar_pdf(doc), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{comisiones_documento.nombre_archivo(doc)}"', "Cache-Control": "no-store"})
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_documento_comisiones"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")


_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _estimador(usuario_id: str, mes, perfil):
    return await comisiones_excel.armar(usuario_id, mes or None, await _uf_del_dia(), datetime.now(ZoneInfo("America/Santiago")).date(), perfil.get("nombre"))


@router.get("/api/comisiones/vendedores/{usuario_id}/excel")
async def api_excel_comisiones(usuario_id: str, request: Request):
    """El estimador de comisión de un vendedor en Excel (con fórmulas, como la planilla del dueño): ``?mes=AAAA-MM`` o todas las ventas confirmadas."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content=_SOLO_ADMIN, status_code=403, media_type="text/plain")
    try:
        datos = await _estimador(usuario_id, request.query_params.get("mes"), perfil)
        return Response(content=comisiones_excel.generar_xlsx(datos), media_type=_XLSX,
                        headers={"Content-Disposition": f'attachment; filename="{comisiones_excel.nombre_archivo(datos)}"', "Cache-Control": "no-store"})
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_excel_comisiones"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")


@router.post("/api/comisiones/vendedores/{usuario_id}/enviar")
async def api_enviar_documento_comisiones(usuario_id: str, request: Request):
    """Envía ese PDF por correo al vendedor (al correo que tiene en el CRM), desde la cuenta de quien lo envía, con el estimador en Excel si ya están cargados los planes de la planilla."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content=_SOLO_ADMIN, status_code=403, media_type="text/plain")
    try:
        cuerpo = await request.json()
    except ValueError:
        cuerpo = {}
    try:
        doc = await _documento(usuario_id, (cuerpo or {}).get("mes") if isinstance(cuerpo, dict) else None, perfil)
        comisiones_documento.exigir_todo_definido(doc)                                  # sin todos los valores definidos por el administrador, no se envía
        destino = str(doc["vendedor"].get("correo") or "").strip()
        if not _CORREO.match(destino):
            raise AppError(f"{doc['vendedor']['nombre']} no tiene un correo válido en el CRM.", 400)
        if not get_settings().google_service_account_json:
            raise AppError("El envío de correos no está configurado en el servidor.", 503)
        alias = perfil.get("email_alias") or perfil.get("correo") or get_settings().email_admin or ""
        if "@" not in alias:
            raise AppError("Tu usuario no tiene un correo configurado para enviar. Pídele a otro administrador que lo agregue.", 400)
        remitente = f"{perfil.get('nombre') or 'QueSubsidio'} <{alias}>" if "<" not in alias else alias
        asunto = comisiones_documento.asunto(doc)
        adjuntos = [{"filename": comisiones_documento.nombre_archivo(doc), "content": comisiones_documento.generar_pdf(doc), "content_type": "application/pdf"}]
        try:                                                                           # el estimador va si hay planes cargados; si no, sale solo el PDF
            datos = await _estimador(usuario_id, (cuerpo or {}).get("mes") if isinstance(cuerpo, dict) else None, perfil)
            adjuntos.append({"filename": comisiones_excel.nombre_archivo(datos), "content": comisiones_excel.generar_xlsx(datos), "content_type": _XLSX})
        except AppError as e:
            if e.status_code != 503:
                raise
        try:
            await _gmail_send(from_addr=remitente, to=[destino], subject=asunto, html=comisiones_documento.html_correo(doc, con_excel=len(adjuntos) > 1), attachments=adjuntos)
        except Exception as e:
            await comisiones_documento.registrar_envio(destino, asunto, False, type(e).__name__)
            raise
        await comisiones_documento.registrar_envio(destino, asunto, True, None)
        return {"ok": True, "destino": destino, "ventas": len(doc["ventas"]), "total_uf": doc["total_uf"], "excel": len(adjuntos) > 1}
    except Exception as e:
        return Response(content=mensaje_publico(e, "api_enviar_documento_comisiones"), status_code=e.status_code if isinstance(e, AppError) else 500, media_type="text/plain")
