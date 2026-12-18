"""Documentos de un prospecto en la base: guardar y listar, y completar el tipo de una foto sin nombre con lo que el cliente
escribe (antes de registrarla, según la hora de envío de WhatsApp, o después). Va aparte de ``documentos.py``, que son solo
reglas puras sin red.

Movido sin cambios desde main.py (Fase 6, tramo 2, lote C2).
"""
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional

import httpx

from app.clients.supabase import _supabase_request
from app.services.documentos import clasificar_texto_documento


logger = logging.getLogger("wtsp_pita")


# ── Documentos «quitados» (descartados): se ven como activos los que NO tienen ``descartado_en`` ──────────────────────────────────
# Un ejecutivo puede quitar un documento para subir otro en su lugar; el quitado queda de respaldo (archivo y registro intactos), solo deja de contar. Si la base aún no tiene las columnas
# (falta el SQL 2026-11-26_documento_descartado.sql), todo se comporta como siempre: nada está descartado.

def falta_columna_descartado(e: BaseException) -> bool:
    """¿El error de la base es «no existe la columna descartado_en» (todavía no se corrió el SQL)?"""
    return isinstance(e, httpx.HTTPStatusError) and e.response is not None and e.response.status_code in (400, 404) and "descartado_" in (e.response.text or "")


async def leer_documentos(params: Dict[str, str], *, solo_activos: bool = True) -> List[Dict]:
    """Los documentos que piden ``params``, sin los descartados (``solo_activos=False`` los incluye todos)."""
    if not solo_activos:
        return await _supabase_request("GET", "/Documento", params=params) or []
    try:
        return await _supabase_request("GET", "/Documento", params={**params, "descartado_en": "is.null"}) or []
    except httpx.HTTPStatusError as e:
        if not falta_columna_descartado(e):
            raise
        return await _supabase_request("GET", "/Documento", params=params) or []


async def descartar_documento(doc_id: str, usuario_id: Optional[str]) -> None:
    """Marca el documento como descartado (queda de respaldo). Lanza el error de la base si falta el SQL (ver ``falta_columna_descartado``)."""
    from datetime import datetime as _dt
    await _supabase_request("PATCH", "/Documento", params={"id": f"eq.{doc_id}"},
                            json={"descartado_en": _dt.now(timezone.utc).isoformat(), "descartado_por": usuario_id}, extra_headers={"Prefer": "return=minimal"})


async def restaurar_documento(doc_id: str) -> None:
    """Deshace ``descartar_documento``: el documento vuelve a estar vigente (se usa si falla algo después de haberlo reemplazado)."""
    await _supabase_request("PATCH", "/Documento", params={"id": f"eq.{doc_id}"}, json={"descartado_en": None, "descartado_por": None}, extra_headers={"Prefer": "return=minimal"})


async def insertar_documento(
    *,
    prospecto_id: str,
    tipo: str,
    nombre_archivo: str,
    url_storage: Optional[str] = None,
    wa_media_id: Optional[str] = None,
    mime_type: Optional[str] = None,
) -> Dict:
    data = await _supabase_request(
        "POST",
        "/Documento",
        json={
            "prospecto_id": prospecto_id,
            "tipo":          tipo,
            "nombre_archivo": nombre_archivo,
            "url_storage":   url_storage,
            "wa_media_id":   wa_media_id,
            "mime_type":     mime_type,
            "verificado":    False,
        },
        extra_headers={"Prefer": "return=representation"},
    )
    return data[0] if data else {}


# Minutos hasta los que un archivo sin tipo ("otro") puede recibir tipo por lo que el cliente escriba después.
VENTANA_TIPO_POR_TEXTO_MIN = 15
# Los avisos de Meta pueden llegar en otro orden y su reloj no es el de este servidor: un texto recibido unos segundos
# "antes" de la hora de envío del archivo igual cuenta como escrito junto con él.
TOLERANCIA_RELOJ_S = 5


async def _tipo_segun_textos(prospecto_id: str, operador: str, instante: str) -> Optional[str]:
    """Tipo de documento que nombra el primer mensaje del cliente recibido desde ``instante`` (operador "gt" o "gte")."""
    textos = await _supabase_request("GET", "/Mensaje", params={
        "prospecto_id": f"eq.{prospecto_id}", "direccion": "eq.entrante", "creado_en": f"{operador}.{instante}",
        "select": "texto", "order": "creado_en.asc", "limit": "20",
    }) or []
    for fila in textos:
        texto = (fila.get("texto") or "").strip()
        tipo = None if texto.startswith("[") else clasificar_texto_documento(texto)   # "[IMAGE] …" es el registro de un archivo
        if tipo:
            return tipo
    return None


async def _sin_tipo_recientes(prospecto_id: str) -> List[Dict]:
    """Los archivos de WhatsApp de esa conversación que siguen «otro» y llegaron dentro de la ventana de tiempo."""
    desde = (datetime.now(timezone.utc) - timedelta(minutes=VENTANA_TIPO_POR_TEXTO_MIN)).isoformat()
    return await _supabase_request("GET", "/Documento", params={
        "prospecto_id": f"eq.{prospecto_id}", "tipo": "eq.otro", "wa_media_id": "not.is.null",
        "creado_en": f"gte.{desde}", "select": "id,creado_en", "order": "creado_en.asc", "limit": "10",
    }) or []


async def etiquetar_documentos_sin_tipo(prospecto_id: str) -> int:
    """Una foto de WhatsApp casi nunca trae nombre, así que llega como tipo "otro". Si después el cliente escribe qué
    era ("mi libreta de ahorro"), ese tipo se le pone al archivo. Devuelve cuántos archivos se etiquetaron.

    Solo se etiqueta cuando hay UN SOLO archivo sin tipo esperando: con varias fotos seguidas y una sola frase no se sabe a cuál se refiere (una frase como «mi informe de deudas»
    etiquetaba las tres fotos de un cliente aunque fueran de documentos distintos). Con varias, todas quedan «Sin clasificar» y las clasifica el ejecutivo (regla del dueño, 2026-12-17)."""
    sin_tipo = await _sin_tipo_recientes(prospecto_id)
    if len(sin_tipo) != 1:
        return 0
    etiquetados = 0
    for doc in sin_tipo:
        tipo = await _tipo_segun_textos(prospecto_id, "gt", doc["creado_en"])
        if tipo:
            await _supabase_request("PATCH", "/Documento", params={"id": f"eq.{doc['id']}"}, json={"tipo": tipo})
            etiquetados += 1
    return etiquetados


async def tipo_por_texto_desde_envio(prospecto_id: str, timestamp_envio: Any) -> Optional[str]:
    """Al registrar un archivo: lo que el cliente escribió desde que lo ENVIÓ (la hora de WhatsApp), aunque el archivo
    haya tardado en procesarse y el texto ya estuviera guardado."""
    try:
        envio = datetime.fromtimestamp(int(timestamp_envio), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    if await _sin_tipo_recientes(prospecto_id):          # ya hay otro archivo sin tipo esperando (este aún no está registrado): con varios no se sabe a cuál se refiere la frase
        return None
    desde = max(envio - timedelta(seconds=TOLERANCIA_RELOJ_S),
                datetime.now(timezone.utc) - timedelta(minutes=VENTANA_TIPO_POR_TEXTO_MIN))
    return await _tipo_segun_textos(prospecto_id, "gte", desde.isoformat())


async def obtener_documentos_prospecto(prospecto_id: str) -> List[Dict]:
    """Los documentos vigentes del prospecto (sin los quitados): con ellos el bot cuenta qué falta."""
    return await leer_documentos({
        "prospecto_id": f"eq.{prospecto_id}",
        "select": "tipo,nombre_archivo,verificado,creado_en",
        "order": "creado_en.asc",
    })
