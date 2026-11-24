"""Ticketera: levantar un ticket (cualquier persona con sesión), ver los propios, y —solo el owner— revisar todos, responderlos y marcarlos. Ver ``app/services/tickets.py``."""
from typing import List

from fastapi import APIRouter, File, Form, Request, Response, UploadFile

from app.clients.supabase_auth import _get_usuario_actual
from app.core.errors import AppError, respuesta_error
from app.core.permisos import _solo_owner
from app.services import tickets as tk

router = APIRouter()

_SOLO_OWNER = "Solo el owner puede revisar los tickets."


async def _owner(request: Request):
    """``(perfil, None)`` si es el owner; si no, ``(None, respuesta de error)``."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return None, Response(content="Unauthorized", status_code=401)
    if not _solo_owner(perfil):
        return None, Response(content=_SOLO_OWNER, status_code=403, media_type="text/plain")
    return perfil, None


@router.post("/api/tickets")
async def api_crear_ticket(request: Request, inmobiliaria: str = Form(""), correo: str = Form(""), descripcion: str = Form(""), cliente_ref: str = Form(""),
                           adjuntos: List[UploadFile] = File(default=[])):
    """Levanta un ticket: ``inmobiliaria``, ``correo``, ``descripcion``, ``cliente_ref`` (opcional) y hasta 5 imágenes en ``adjuntos``."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    try:
        datos = tk.limpiar(inmobiliaria, correo, descripcion, cliente_ref)
        if len(adjuntos) > tk.MAX_ADJUNTOS:
            raise AppError(f"Puedes adjuntar hasta {tk.MAX_ADJUNTOS} imágenes.", 400)
        leidos = [(a.filename or "imagen", await a.read(tk.MAX_BYTES + 1)) for a in adjuntos]
        ticket = await tk.crear(perfil, datos, tk.validar_adjuntos(leidos))
        return {"ok": True, "id": ticket.get("id")}
    except Exception as e:
        return respuesta_error(e, contexto="api_crear_ticket")


@router.get("/api/tickets/mios")
async def api_mis_tickets(request: Request):
    """Los tickets que levantó esta persona (los 50 más recientes), con su estado y la respuesta del equipo."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    try:
        return await tk.listar_mios(perfil)
    except Exception as e:
        return respuesta_error(e, contexto="api_mis_tickets")


@router.get("/api/tickets/resumen")
async def api_resumen_tickets(request: Request):
    """Cuántos tickets hay pendientes y en revisión (aviso del menú). Solo el owner."""
    perfil, error = await _owner(request)
    if error:
        return error
    try:
        return await tk.resumen()
    except Exception as e:
        return respuesta_error(e, contexto="api_resumen_tickets")


@router.get("/api/tickets")
async def api_listar_tickets(request: Request, estado: str = "pendiente", limite: int = 100, desde: int = 0):
    """Todos los tickets, del más reciente al más antiguo. ``estado``: pendiente, en_revision, resuelto o todos. Solo el owner."""
    perfil, error = await _owner(request)
    if error:
        return error
    try:
        return await tk.listar(estado if estado in tk.ESTADOS else None, limite, desde)
    except Exception as e:
        return respuesta_error(e, contexto="api_listar_tickets")


@router.patch("/api/tickets/{ticket_id}")
async def api_actualizar_ticket(ticket_id: int, request: Request):
    """El owner cambia el estado del ticket (``estado``) y deja su respuesta (``respuesta``, opcional)."""
    perfil, error = await _owner(request)
    if error:
        return error
    try:
        cuerpo = await request.json()
    except ValueError:
        return Response(content="No se pudo leer la solicitud.", status_code=400, media_type="text/plain")
    try:
        cuerpo = cuerpo if isinstance(cuerpo, dict) else {}
        return {"ok": True, "ticket": await tk.actualizar(ticket_id, perfil, cuerpo.get("estado"), cuerpo.get("respuesta"))}
    except Exception as e:
        return respuesta_error(e, contexto="api_actualizar_ticket")


@router.get("/api/tickets/{ticket_id}/adjuntos/{n}")
async def api_adjunto_ticket(ticket_id: int, n: int, request: Request):
    """Un pantallazo del ticket (la imagen). Solo quien levantó el ticket y el owner."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    try:
        contenido, mime = await tk.adjunto(ticket_id, n, perfil)
    except Exception as e:
        return respuesta_error(e, contexto="api_adjunto_ticket")
    return Response(content=contenido, media_type=mime, headers={"Content-Disposition": "inline", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300"})
