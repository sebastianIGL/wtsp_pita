"""Avisos al ejecutivo asignado por WhatsApp (plantilla ``recordatorio_wtsp``) y al admin (WhatsApp y correo).

Los avisos de ``_notificar_ejecutivo_wa`` (08:00–24:00) y ``_notificar_recordatorio_estado`` (09:00–19:00, hora de Chile)
esperan dentro de la propia función, con ``asyncio.sleep``, hasta que abre el horario. Esa espera vive solo en la memoria
del proceso: si el servidor se reinicia mientras un aviso duerme, el aviso se pierde (no se guarda nada). Es el comportamiento
de siempre y sigue siendo el predeterminado; los tests lo dejan fijado.

Con ``AVISOS_PERSISTENTES`` encendido, esas dos funciones guardan el aviso en la cola de la base de datos
(``avisos_cola.py``) en vez de dormir: el aviso sobrevive a un reinicio y no sale dos veces. Si guardarlo falla (tabla sin
crear, base caída) se usa la espera en memoria de siempre, para no perder el aviso.

Movido sin cambios desde main.py (Fase 6, tramo 2, lote C2).
"""
import asyncio
import logging
from typing import Any, Dict, Optional, Tuple

from app.clients.supabase import _supabase_request
from app.clients.whatsapp import send_whatsapp_template
from app.core.config import get_settings
from app.core.utilidades import _normalizar_wamid, _normalize_phone
from app.services.horarios import (
    _dentro_horario_avisos,
    _dentro_horario_urgente,
    _segundos_hasta_horario_avisos,
    _segundos_hasta_horario_urgente,
)
from app.services.proyectos import obtener_proyecto_por_id

logger = logging.getLogger("wtsp_pita")


def _wamid_de(respuesta: Any) -> Optional[str]:
    """Identificador que devuelve Meta al aceptar un mensaje (None si la respuesta no lo trae)."""
    try:
        return _normalizar_wamid(((respuesta or {}).get("messages") or [{}])[0].get("id"))
    except Exception:
        return None


# Lo que lee el ejecutivo en el WhatsApp (la clave es la que se guarda en la cola)
_TEXTOS_URGENTES = {"necesita_ayuda": "Pide que lo contacten"}


async def _enviar_aviso_urgente(cliente_id: int, nombre_cliente: str, accion: str) -> Tuple[Dict[str, Any], Optional[str]]:
    """Cuerpo del aviso urgente al ejecutivo asignado, sin la espera de horario ni el manejo de errores. Devuelve
    (resultado, wamid); las excepciones (base, red, Meta) suben a quien llama: el camino de siempre las registra y
    devuelve el motivo, y la cola persistente reintenta."""
    clientes = await _supabase_request("GET", "/Cliente",
        params={"id": f"eq.{cliente_id}", "select": "usuario_id,Proyecto(nombre)", "limit": "1"}) or []
    if not clientes or not clientes[0].get("usuario_id"):
        return {"ok": False, "motivo": "sin ejecutivo asignado"}, None
    proyecto_nombre = (clientes[0].get("Proyecto") or {}).get("nombre") or "Sin proyecto"
    usuarios = await _supabase_request("GET", "/Usuario",
        params={"id": f"eq.{clientes[0]['usuario_id']}", "select": "nombre,celular", "limit": "1"}) or []
    if not usuarios:
        return {"ok": False, "motivo": "ejecutivo no encontrado"}, None
    celular = _normalize_phone(usuarios[0].get("celular") or "")
    if not celular:
        return {"ok": False, "motivo": f"ejecutivo '{usuarios[0].get('nombre') or ''}' sin celular configurado"}, None
    respuesta = await send_whatsapp_template(
        to=celular,
        template_name="recordatorio_wtsp",
        language_code="es_CL",
        body_text_params=[nombre_cliente, _TEXTOS_URGENTES.get(accion, accion), proyecto_nombre],
    )
    logger.info("WA notif ejecutivo → %s | cliente=%s | accion=%s | proyecto=%s",
                celular, nombre_cliente, accion, proyecto_nombre)
    return {"ok": True}, _wamid_de(respuesta)


async def _encolar(cliente_id: int, tipo: str, nombre_cliente: str) -> Optional[Dict[str, Any]]:
    """Guarda el aviso en la cola persistente (y lo envía enseguida si ya es hora). Devuelve su resultado, o None si no se
    pudo guardar: entonces quien llama usa la espera en memoria de siempre."""
    from app.services import avisos_cola      # aquí y no arriba: avisos_cola importa este módulo
    try:
        return await avisos_cola.avisar(cliente_id, tipo, nombre_cliente)
    except Exception as e:
        logger.warning("Avisos persistentes: no se pudo guardar el aviso (%s): se usa la espera en memoria", e)
        return None


async def _notificar_ejecutivo_wa(cliente_id: int, nombre_cliente: str, accion: str) -> Dict[str, Any]:
    """Envía notificación WA al ejecutivo asignado al cliente (template recordatorio_wtsp).
    Retorna {"ok": True} si se envió, o {"ok": False, "motivo": "..."} si no se pudo."""
    if accion == "necesita_ayuda" and get_settings().avisos_persistentes:
        encolado = await _encolar(cliente_id, "necesita_ayuda", nombre_cliente)
        if encolado is not None:
            return encolado
    if not _dentro_horario_urgente():
        # Horario ampliado (08:00–24:00 hora Chile) para no despertar al ejecutivo de madrugada,
        # pero sin retrasarlo tanto como los avisos rutinarios.
        await asyncio.sleep(_segundos_hasta_horario_urgente())
    try:
        resultado, _ = await _enviar_aviso_urgente(cliente_id, nombre_cliente, accion)
        return resultado
    except Exception as e:
        logger.warning("No se pudo notificar ejecutivo WA: %s", e)
        return {"ok": False, "motivo": str(e)}


_TEXTOS_RECORDATORIO = {
    "primer_documento": "Recibió su primer documento",
    "docs_completos":   "Documentos completos, listo para llamar",
}


async def _enviar_recordatorio(cliente_id: int, nombre_cliente: str, tipo: str, texto: str) -> Tuple[Dict[str, Any], Optional[str]]:
    """Cuerpo del aviso de documentos al ejecutivo asignado, sin la espera de horario ni el manejo de errores. Devuelve
    (resultado, wamid); las excepciones suben a quien llama (ver _enviar_aviso_urgente)."""
    clientes = await _supabase_request("GET", "/Cliente",
        params={"id": f"eq.{cliente_id}",
                "select": "usuario_id,estado_gestion,ultimo_recordatorio_tipo,"
                          "ultimo_recordatorio_estado_gestion,Proyecto(nombre)",
                "limit": "1"}) or []
    if not clientes:
        return {"ok": False, "motivo": "cliente no encontrado"}, None
    c = clientes[0]
    if not c.get("usuario_id"):
        return {"ok": False, "motivo": "sin ejecutivo asignado"}, None

    estado_gestion_actual = c.get("estado_gestion")
    if (c.get("ultimo_recordatorio_tipo") == tipo
            and c.get("ultimo_recordatorio_estado_gestion") == estado_gestion_actual):
        return {"ok": False, "motivo": "ya notificado — pendiente de que el ejecutivo cambie el estado de gestión"}, None

    proyecto_nombre = (c.get("Proyecto") or {}).get("nombre") or "Sin proyecto"
    usuarios = await _supabase_request("GET", "/Usuario",
        params={"id": f"eq.{c['usuario_id']}", "select": "nombre,celular", "limit": "1"}) or []
    if not usuarios:
        return {"ok": False, "motivo": "ejecutivo no encontrado"}, None
    celular = _normalize_phone(usuarios[0].get("celular") or "")
    if not celular:
        return {"ok": False, "motivo": f"ejecutivo '{usuarios[0].get('nombre') or ''}' sin celular configurado"}, None

    respuesta = await send_whatsapp_template(
        to=celular,
        template_name="recordatorio_wtsp",
        language_code="es_CL",
        body_text_params=[nombre_cliente, texto, proyecto_nombre],
    )
    await _supabase_request("PATCH", "/Cliente",
        params={"id": f"eq.{cliente_id}"},
        json={"ultimo_recordatorio_tipo": tipo, "ultimo_recordatorio_estado_gestion": estado_gestion_actual},
        extra_headers={"Prefer": "return=minimal"})
    logger.info("WA recordatorio → %s | cliente=%s | tipo=%s | proyecto=%s",
                celular, nombre_cliente, tipo, proyecto_nombre)
    return {"ok": True}, _wamid_de(respuesta)


async def _notificar_recordatorio_estado(cliente_id: int, nombre_cliente: str, tipo: str) -> Dict[str, Any]:
    """Avisa al ejecutivo asignado cuando el bot mueve al cliente a un estado puntual
    ('primer_documento' | 'docs_completos'). No vuelve a enviar el mismo tipo de aviso
    hasta que el ejecutivo cambie estado_gestion (reconociendo que ya actuó)."""
    if tipo in _TEXTOS_RECORDATORIO and get_settings().avisos_persistentes:
        encolado = await _encolar(cliente_id, tipo, nombre_cliente)
        if encolado is not None:
            return encolado
    if not _dentro_horario_avisos():
        # No despertar al ejecutivo fuera de horario — esperar a que abra 9:00 hora Chile
        # (horario fijo de avisos, independiente del horario del bot).
        await asyncio.sleep(_segundos_hasta_horario_avisos())
    texto = _TEXTOS_RECORDATORIO.get(tipo)
    if not texto:
        return {"ok": False, "motivo": f"tipo '{tipo}' inválido"}
    try:
        resultado, _ = await _enviar_recordatorio(cliente_id, nombre_cliente, tipo, texto)
        return resultado
    except Exception as e:
        logger.warning("No se pudo enviar recordatorio WA: %s", e)
        return {"ok": False, "motivo": str(e)}


async def _notificar_interesado(prospecto_id: str) -> None:
    """Avisa al admin/ejecutivo asignado cuando un prospecto confirma interés (llega a DOCUMENTACION)."""
    try:
        rows = await _supabase_request("GET", "/Prospecto",
            params={"id": f"eq.{prospecto_id}", "select": "nombre,telefono_e164,cliente_id", "limit": "1"}) or []
        if not rows:
            return
        p = rows[0]
        nombre = p.get("nombre") or "Cliente"
        # Buscar proyecto desde el cliente si existe
        proyecto_nombre = ""
        if p.get("cliente_id"):
            cli = await _supabase_request("GET", "/Cliente",
                params={"id": f"eq.{p['cliente_id']}", "select": "proyecto_id", "limit": "1"}) or []
            if cli and cli[0].get("proyecto_id"):
                proy = await obtener_proyecto_por_id(cli[0]["proyecto_id"])
                proyecto_nombre = (proy or {}).get("nombre", "")

        # Con la plantilla de avisos (la misma que le llega al ejecutivo): un mensaje libre solo se entrega si esa persona escribió en las últimas 24 horas, y casi nunca es así
        notify_phone = get_settings().admin_notify_phone
        if notify_phone:
            try:
                await send_whatsapp_template(to=notify_phone, template_name="recordatorio_wtsp", language_code="es_CL",
                                             body_text_params=[nombre, "Confirmó interés y está reuniendo documentos", proyecto_nombre or "Sin proyecto"])
            except Exception as e:
                logger.warning("Notificación interesado WA fallida: %s", e)
    except Exception:
        logger.exception("Error en _notificar_interesado")
