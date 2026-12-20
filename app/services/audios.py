"""Audios que manda el cliente por WhatsApp: se guardan en un bucket privado propio para que quien lo atiende pueda escucharlos desde el CRM.

La ruta del archivo sale de la conversación y del identificador del mensaje en WhatsApp, así no hace falta ninguna columna nueva. Requiere el bucket ``audios-clientes``
(``supabase/migraciones/2026-12-20_bucket_audios.sql``); mientras no exista, el mensaje y el aviso siguen igual y solo no queda el audio.
"""
import hashlib
import logging
from typing import Any, Dict

from app.clients.supabase_storage import descargar_de_bucket, subir_a_bucket
from app.clients.whatsapp import descargar_media_whatsapp

logger = logging.getLogger("wtsp_pita")

BUCKET = "audios-clientes"
MAX_BYTES = 16 * 1024 * 1024                     # el máximo que acepta WhatsApp para un audio
TIPOS = ("audio/ogg", "audio/mpeg", "audio/mp4", "audio/aac", "audio/amr")


def ruta_audio(prospecto_id: str, wamid: str) -> str:
    return f"{prospecto_id}/{hashlib.sha256(str(wamid).encode()).hexdigest()[:32]}"


def tipo_de_audio(contenido: bytes) -> str:
    """El tipo real según el comienzo del archivo (las notas de voz de WhatsApp son Ogg)."""
    if contenido[:4] == b"OggS":
        return "audio/ogg"
    if contenido[4:8] == b"ftyp":
        return "audio/mp4"
    if contenido[:5] == b"#!AMR":
        return "audio/amr"
    if contenido[:3] == b"ID3" or contenido[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "audio/mpeg"
    if contenido[:2] in (b"\xff\xf1", b"\xff\xf9"):
        return "audio/aac"
    return "application/octet-stream"


async def guardar_audio(msg: Dict[str, Any], prospecto_id: str) -> bool:
    """Descarga el audio de Meta y lo guarda. Nunca lanza: si falla, queda el aviso y el texto en la conversación."""
    media_id = (msg.get("audio") or {}).get("id")
    if not media_id or not msg.get("id"):
        return False
    try:
        contenido, mime, _ = await descargar_media_whatsapp(media_id)
        tipo = (mime or "").split(";")[0].strip().lower()
        if len(contenido) > MAX_BYTES or tipo not in TIPOS:
            logger.warning("Audio no guardado: tipo %s, %s bytes", tipo, len(contenido))
            return False
        await subir_a_bucket(BUCKET, ruta_audio(prospecto_id, msg["id"]), contenido, tipo)
        return True
    except Exception as e:
        logger.warning("Audio no guardado (%s)", type(e).__name__)
        return False


async def leer_audio(prospecto_id: str, wamid: str) -> bytes:
    return await descargar_de_bucket(BUCKET, ruta_audio(prospecto_id, wamid))
