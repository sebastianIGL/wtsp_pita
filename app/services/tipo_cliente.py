"""El tipo de cliente (dependiente, independiente o Fuerzas Armadas) queda guardado en la ficha, y es UNO solo (pedido del dueño, 2026-12-20).

Se guarda en ``Prospecto.datos.tipo_cliente`` cuando una persona del equipo lo elige o lo usa (evaluación, cotización). Manda sobre lo que el cliente dijo en el chat, y se puede cambiar cuando se quiera:
cada cambio deja una nota en la ficha. Lo leen el bot, la evaluación, «Cotizar» y el panel de interesados (``app.services.documentos.tipo_de_cliente``)."""
import logging
from typing import Any, Dict, Optional

from app.services.clientes_datos import nota_del_sistema
from app.services.documentos import DOCUMENTOS_POR_TIPO, datos_de_documentos, tipo_conocido
from app.services.prospectos import actualizar_datos_prospecto

logger = logging.getLogger("wtsp_pita")


def nombre_del_tipo(tipo: Optional[str]) -> str:
    return DOCUMENTOS_POR_TIPO[tipo][0] if tipo in DOCUMENTOS_POR_TIPO else "sin definir"


async def guardar(cliente_id: int, tipo: str, quien: Optional[str]) -> Optional[Dict[str, Any]]:
    """Deja ``tipo`` como el único tipo del cliente. Devuelve ``{"tipo", "anterior", "cambio"}`` (``cambio``: tenía otro tipo conocido y se corrigió), o ``None`` si no se pudo (no tiene conversación ni teléfono para crearla).
    ``ValueError`` si ``tipo`` no es de la lista. Si ya estaba guardado, no escribe nada."""
    if tipo not in DOCUMENTOS_POR_TIPO:
        raise ValueError("Elige el tipo de cliente de la lista.")
    from app.routers.documentos import _obtener_o_crear_prospecto               # aquí y no arriba: ese módulo importa servicios que importan este
    prospecto = await _obtener_o_crear_prospecto(cliente_id)
    if not prospecto:
        return None
    anterior = tipo_conocido(datos_de_documentos(prospecto))
    blob = prospecto.get("datos") if isinstance(prospecto.get("datos"), dict) else {}
    if blob.get("tipo_cliente") != tipo:
        await actualizar_datos_prospecto(prospecto["id"], {"tipo_cliente": tipo})
    cambio = anterior is not None and anterior != tipo
    if cambio:
        await nota_del_sistema(cliente_id, f"Tipo de cliente cambiado de {nombre_del_tipo(anterior)} a {nombre_del_tipo(tipo)}" + (f" por {quien}" if quien else "") + ". Los documentos que se piden son los del nuevo tipo.", autor="Sistema")
    return {"tipo": tipo, "anterior": anterior, "cambio": cambio}


async def guardar_sin_fallar(cliente_id: int, tipo: Optional[str], quien: Optional[str]) -> None:
    """Para quien lo usa de pasada (p. ej. al enviar una cotización): si no se puede guardar, se registra y no se corta lo que se estaba haciendo."""
    if tipo not in DOCUMENTOS_POR_TIPO:
        return
    try:
        await guardar(cliente_id, tipo, quien)
    except Exception as e:
        logger.warning("Tipo de cliente | no se pudo guardar (%s)", type(e).__name__)
