"""Codeudor de una evaluación: quién es (nombre, apellido y relación con el cliente).

Se guarda dentro del prospecto del cliente (``Prospecto.datos["codeudor"]``), sin columnas nuevas. Los documentos del codeudor (cédula, AFP, liquidaciones, antigüedad e informe de deudas CMF) son
documentos normales del cliente con tipo «…_complementador». Sin ``codeudor`` guardado, la evaluación va solo con el titular.
Un codeudor de las Fuerzas Armadas (``fuerza_armada``) no lleva certificado de AFP ni de antigüedad: solo cédula, liquidaciones e informe CMF (igual que un titular de las Fuerzas Armadas).
"""
import logging
import re
from typing import Any, Dict, Optional

from app.clients.supabase import _supabase_request
from app.core.errors import AppError

logger = logging.getLogger("wtsp_pita")

RELACIONES: Dict[str, str] = {
    "conyuge": "Cónyuge",
    "pareja": "Pareja (conviviente)",
    "padre_madre": "Padre o madre",
    "hijo_a": "Hijo/a",
    "hermano_a": "Hermano/a",
    "otro_familiar": "Otro familiar",
    "otro": "Otra relación",
}
MAX_NOMBRE = 60
_ESPACIOS = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def _texto(valor: Any, campo: str) -> str:
    t = _ESPACIOS.sub(" ", _CONTROL.sub(" ", valor if isinstance(valor, str) else "")).strip()
    if not t:
        raise AppError(f"Escribe el {campo} del codeudor.", 400)
    if len(t) > MAX_NOMBRE:
        raise AppError(f"El {campo} del codeudor es demasiado largo (máximo {MAX_NOMBRE} letras).", 400)
    return t


def limpiar(crudo: Any) -> Optional[Dict[str, str]]:
    """El codeudor ya validado, o ``None`` si no hay codeudor (se quitó). ``AppError`` 400 con el mensaje para la persona si faltan datos o la relación no es de la lista."""
    if crudo is None:
        return None
    if not isinstance(crudo, dict):
        raise AppError("Faltan los datos del codeudor.", 400)
    relacion = crudo.get("relacion")
    if relacion not in RELACIONES:
        raise AppError("Elige la relación del codeudor con el cliente.", 400)
    limpio = {"nombre": _texto(crudo.get("nombre"), "nombre"), "apellido": _texto(crudo.get("apellido"), "apellido"), "relacion": relacion}
    if crudo.get("fuerza_armada") is True:                      # solo se guarda cuando es de las Fuerzas Armadas
        limpio["fuerza_armada"] = True
    return limpio


def para_mostrar(codeudor: Any) -> Optional[Dict[str, str]]:
    """Lo que se muestra en la vista previa y en el correo: nombre completo y relación con su etiqueta. ``None`` si no hay codeudor válido."""
    if not isinstance(codeudor, dict):
        return None
    nombre = " ".join(x for x in (str(codeudor.get("nombre") or "").strip(), str(codeudor.get("apellido") or "").strip()) if x)
    if not nombre:
        return None
    vista = {"nombre": nombre, "relacion": RELACIONES.get(codeudor.get("relacion"), "—")}
    if codeudor.get("fuerza_armada") is True:
        vista["fuerza_armada"] = True
    return vista


async def leer(cliente_id: int) -> Optional[Dict[str, str]]:
    """El codeudor guardado de ese cliente (``None`` si no hay o si no se pudo leer)."""
    try:
        filas = await _supabase_request("GET", "/Prospecto", params={"cliente_id": f"eq.{cliente_id}", "select": "datos", "limit": "1"}) or []
    except Exception as e:
        logger.warning("Codeudor | no se pudo leer el del cliente %s (%s)", cliente_id, type(e).__name__)
        return None
    datos = (filas[0].get("datos") if filas else None) or {}
    c = datos.get("codeudor") if isinstance(datos, dict) else None
    return c if isinstance(c, dict) else None


async def guardar(prospecto: Dict[str, Any], codeudor: Optional[Dict[str, str]]) -> None:
    """Guarda (o quita, con ``None``) el codeudor en el prospecto. Lee y escribe el blob completo: no pisa las demás claves."""
    filas = await _supabase_request("GET", "/Prospecto", params={"id": f"eq.{prospecto['id']}", "select": "datos", "limit": "1"}) or []
    datos = dict((filas[0].get("datos") if filas else None) or {})
    if codeudor is None:
        datos.pop("codeudor", None)
    else:
        datos["codeudor"] = codeudor
    await _supabase_request("PATCH", "/Prospecto", params={"id": f"eq.{prospecto['id']}"}, json={"datos": datos}, extra_headers={"Prefer": "return=minimal"})
