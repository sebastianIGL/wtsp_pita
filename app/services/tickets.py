"""Ticketera: reportes de errores y mejoras que el equipo de TI (el owner) revisa dentro del panel, con una base propia.

Cualquier persona con sesión levanta un ticket (inmobiliaria, correo de contacto, qué hay que solucionar, ID de cliente opcional y hasta 5 pantallazos) y puede ver el estado de los suyos. Solo el owner ve todos,
los marca «En revisión» o «Resuelto» y deja su respuesta. No se manda ningún correo: todo vive en el panel.

Los pantallazos van a un bucket PRIVADO de Storage (``tickets-adjuntos``): solo son imágenes (se comprueba el contenido real del archivo, no lo que diga su nombre) de hasta 5 MB, y solo se muestran a
quien levantó el ticket y al owner, con sesión. Tope de 10 tickets por persona cada 24 horas.
"""
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.clients.supabase import _supabase_request
from app.clients.supabase_storage import descargar_de_bucket, eliminar_de_bucket, subir_a_bucket
from app.core.errors import AppError

logger = logging.getLogger("wtsp_pita")

BUCKET = "tickets-adjuntos"
ESTADOS = ("pendiente", "en_revision", "resuelto")
ETIQUETAS = {"pendiente": "Pendiente", "en_revision": "En revisión", "resuelto": "Resuelto"}
MAX_ADJUNTOS = 5
MAX_BYTES = 5 * 1024 * 1024
MAX_POR_DIA = 10
MIN_DESCRIPCION, MAX_DESCRIPCION = 10, 2000
MAX_RESPUESTA = 2000
_CORREO = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
_REF = re.compile(r"^[\w.#\- ]{1,60}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MENSAJE_SIN_TABLA = "La ticketera aún no está activada. Avisa al equipo de TI."
SELECT_LISTA = "id,usuario_id,usuario_nombre,usuario_rol,inmobiliaria,correo,descripcion,cliente_ref,adjuntos,estado,respuesta,resuelto_en,resuelto_por_nombre,creado_en"


def tipo_de_imagen(b: bytes) -> Optional[Tuple[str, str]]:
    """``(mime, extensión)`` según los primeros bytes del archivo, o ``None`` si no es PNG, JPEG, GIF ni WEBP."""
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if b[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif", "gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def _texto(valor: Any, campo: str, minimo: int, maximo: int, multilinea: bool = False) -> str:
    t = valor if isinstance(valor, str) else ""
    t = _CONTROL.sub(" ", t.replace("\r\n", "\n"))
    t = t.strip() if multilinea else " ".join(t.split())
    if len(t) < minimo:
        raise AppError(f"Escribe {campo}." if minimo <= 1 else f"{campo[0].upper() + campo[1:]} es muy corto: cuéntanos un poco más (mínimo {minimo} letras).", 400)
    if len(t) > maximo:
        raise AppError(f"{campo[0].upper() + campo[1:]} es demasiado largo (máximo {maximo} letras).", 400)
    return t


def limpiar(inmobiliaria: Any, correo: Any, descripcion: Any, cliente_ref: Any) -> Dict[str, Any]:
    """Los datos del ticket ya validados. ``AppError`` 400 con el mensaje para la persona."""
    c = _texto(correo, "tu correo", 1, 200).lower()
    if not _CORREO.match(c):
        raise AppError("Escribe un correo válido para avisarte cuando esté solucionado.", 400)
    ref = " ".join(str(cliente_ref or "").split())
    if ref and not _REF.match(ref):
        raise AppError("El ID de cliente solo puede llevar letras, números y guiones.", 400)
    return {"inmobiliaria": _texto(inmobiliaria, "el nombre de la inmobiliaria", 1, 255), "correo": c,
            "descripcion": _texto(descripcion, "la descripción", MIN_DESCRIPCION, MAX_DESCRIPCION, multilinea=True), "cliente_ref": ref or None}


def validar_adjuntos(archivos: List[Tuple[str, bytes]]) -> List[Tuple[str, bytes, str, str]]:
    """``[(nombre, contenido)]`` → ``[(nombre, contenido, mime, extensión)]``. ``AppError`` 400 si son demasiados, pesan más de 5 MB o no son imágenes."""
    if len(archivos) > MAX_ADJUNTOS:
        raise AppError(f"Puedes adjuntar hasta {MAX_ADJUNTOS} imágenes.", 400)
    salida = []
    for nombre, contenido in archivos:
        if len(contenido) > MAX_BYTES:
            raise AppError(f"«{(nombre or 'imagen')[:40]}» pesa más de {MAX_BYTES // (1024 * 1024)} MB.", 400)
        tipo = tipo_de_imagen(contenido)
        if not tipo:
            raise AppError("Solo se aceptan imágenes (PNG, JPG, WEBP o GIF).", 400)
        salida.append((" ".join((nombre or "imagen").split())[:80], contenido, tipo[0], tipo[1]))
    return salida


def _sin_tabla(e: Exception) -> bool:
    import httpx
    return isinstance(e, httpx.HTTPStatusError) and e.response is not None and e.response.status_code in (400, 404)


async def crear(perfil: Dict[str, Any], datos: Dict[str, Any], archivos: List[Tuple[str, bytes, str, str]]) -> Dict[str, Any]:
    """Crea el ticket (sube primero los pantallazos y guarda sus rutas). Si no se pudo guardar el ticket, borra lo que alcanzó a subir."""
    desde = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    try:
        hoy = await _supabase_request("GET", "/Ticket", params={"usuario_id": f"eq.{perfil['id']}", "creado_en": f"gte.{desde}", "select": "id", "limit": str(MAX_POR_DIA)}) or []
    except Exception as e:
        if _sin_tabla(e):
            raise AppError(MENSAJE_SIN_TABLA, 503)
        raise
    if len(hoy) >= MAX_POR_DIA:
        raise AppError(f"Ya levantaste {MAX_POR_DIA} tickets en las últimas 24 horas. Espera a que el equipo revise los anteriores.", 429)
    carpeta = f"{perfil['id']}/{uuid.uuid4().hex}"
    adjuntos: List[Dict[str, Any]] = []
    try:
        for i, (nombre, contenido, mime, ext) in enumerate(archivos):
            ruta = f"{carpeta}/{i + 1}.{ext}"
            await subir_a_bucket(BUCKET, ruta, contenido, mime)
            adjuntos.append({"ruta": ruta, "nombre": nombre, "mime": mime, "bytes": len(contenido)})
        filas = await _supabase_request("POST", "/Ticket", json={**datos, "usuario_id": perfil["id"], "usuario_nombre": (perfil.get("nombre") or "")[:120] or None, "usuario_rol": perfil.get("rol"),
                                                                 "adjuntos": adjuntos, "estado": "pendiente"}, extra_headers={"Prefer": "return=representation"}) or []
    except Exception:
        for a in adjuntos:
            try:
                await eliminar_de_bucket(BUCKET, a["ruta"])
            except Exception as e:
                logger.warning("Ticketera | no se pudo limpiar un adjunto de un ticket que no se guardó (%s)", type(e).__name__)
        raise
    return filas[0] if filas else {}


def _publico(f: Dict[str, Any]) -> Dict[str, Any]:
    """La fila tal como se muestra: las rutas internas del almacenamiento nunca salen, solo el nombre y el número de cada adjunto."""
    adj = [{"n": i, "nombre": a.get("nombre") or f"Imagen {i + 1}"} for i, a in enumerate(f.get("adjuntos") or []) if isinstance(a, dict)]
    return {**{k: v for k, v in f.items() if k != "adjuntos"}, "adjuntos": adj, "estado_texto": ETIQUETAS.get(f.get("estado"), f.get("estado"))}


async def listar_mios(perfil: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        filas = await _supabase_request("GET", "/Ticket", params={"usuario_id": f"eq.{perfil['id']}", "select": SELECT_LISTA, "order": "creado_en.desc", "limit": "50"}) or []
    except Exception as e:
        if _sin_tabla(e):
            return []
        raise
    return [_publico(f) for f in filas]


async def listar(estado: Optional[str], limite: int = 100, desde: int = 0) -> List[Dict[str, Any]]:
    params = {"select": SELECT_LISTA, "order": "creado_en.desc", "limit": str(max(1, min(limite, 200))), "offset": str(max(0, desde))}
    if estado in ESTADOS:
        params["estado"] = f"eq.{estado}"
    try:
        filas = await _supabase_request("GET", "/Ticket", params=params) or []
    except Exception as e:
        if _sin_tabla(e):
            raise AppError(MENSAJE_SIN_TABLA, 503)
        raise
    return [_publico(f) for f in filas]


async def resumen() -> Dict[str, int]:
    """Cuántos tickets hay en cada estado (para el aviso del menú). Sin tabla, todo en cero."""
    cuenta = {e: 0 for e in ESTADOS}
    try:
        for f in await _supabase_request("GET", "/Ticket", params={"select": "estado", "estado": "in.(pendiente,en_revision)", "limit": "5000"}) or []:
            if f.get("estado") in cuenta:
                cuenta[f["estado"]] += 1
    except Exception as e:
        if not _sin_tabla(e):
            raise
    return cuenta


async def actualizar(ticket_id: int, perfil: Dict[str, Any], estado: Any, respuesta: Any) -> Dict[str, Any]:
    """El owner cambia el estado y/o deja su respuesta. ``AppError`` 400/404 con el mensaje para la persona."""
    if estado not in ESTADOS:
        raise AppError("Elige un estado válido.", 400)
    resp = None
    if respuesta not in (None, ""):
        resp = _texto(respuesta, "la respuesta", 1, MAX_RESPUESTA, multilinea=True)
    cambios: Dict[str, Any] = {"estado": estado, "respuesta": resp, "actualizado_en": datetime.now(timezone.utc).isoformat()}
    if estado == "resuelto":
        cambios.update({"resuelto_en": datetime.now(timezone.utc).isoformat(), "resuelto_por": perfil["id"], "resuelto_por_nombre": (perfil.get("nombre") or "")[:120] or None})
    else:
        cambios.update({"resuelto_en": None, "resuelto_por": None, "resuelto_por_nombre": None})
    filas = await _supabase_request("PATCH", "/Ticket", params={"id": f"eq.{ticket_id}"}, json=cambios, extra_headers={"Prefer": "return=representation"}) or []
    if not filas:
        raise AppError("Ese ticket ya no existe.", 404)
    return _publico(filas[0])


async def adjunto(ticket_id: int, n: int, perfil: Dict[str, Any]) -> Tuple[bytes, str]:
    """El pantallazo número ``n`` del ticket. Solo lo ve quien levantó el ticket y el owner (``AppError`` 404 en cualquier otro caso: no se confirma que exista)."""
    filas = await _supabase_request("GET", "/Ticket", params={"id": f"eq.{ticket_id}", "select": "usuario_id,adjuntos", "limit": "1"}) or []
    if not filas:
        raise AppError("No encontrado.", 404)
    es_owner = perfil.get("rol") == "owner"
    if not es_owner and str(filas[0].get("usuario_id")) != str(perfil.get("id")):
        raise AppError("No encontrado.", 404)
    adj = [a for a in (filas[0].get("adjuntos") or []) if isinstance(a, dict)]
    if n < 0 or n >= len(adj):
        raise AppError("No encontrado.", 404)
    mime = adj[n].get("mime") if adj[n].get("mime") in ("image/png", "image/jpeg", "image/gif", "image/webp") else "application/octet-stream"
    return await descargar_de_bucket(BUCKET, adj[n]["ruta"]), mime
