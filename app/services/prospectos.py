"""Prospectos (los contactos que escriben por WhatsApp): crear o actualizar por teléfono, guardar los datos que el bot extrae de
la conversación y el paso en que va, leer uno por id y cambiarle el proyecto. Al pasar a DOCUMENTACION avisa al admin.

Movido sin cambios desde main.py (Fase 6, tramo 2, lote C2).
"""
import asyncio
import logging
from typing import Any, Dict, Optional

from app.clients.supabase import _supabase_request
from app.core.utilidades import _utc_now_iso
from app.services import clientes_datos as cd
from app.services.avisos import _notificar_interesado
from app.services.documentos import _CAMPOS_CALIFICACION
from app.services.temperatura import recalcular_cliente

logger = logging.getLogger("wtsp_pita")


# Campos que tienen columna propia en Prospecto (no van al blob datos)
_CAMPOS_COLUMNA_PROPIA: set = {
    *_CAMPOS_CALIFICACION,
    "motivo_no_interesado", "fecha_tentativa_recontacto", "opt_out",
    "paso_origen_no_interesado",
    "motivo_no_califica", "quiere_contacto_ejecutivo", "intencion_regularizar",
    "renta_mensual", "numero_integrantes", "integrantes_rsh",
}


def _limpiar_credito(nuevos: Dict) -> Dict[str, Any]:
    """Valida lo que el modelo extrae sobre antigüedad y deudas (viaja en el blob ``datos``): un valor absurdo se descarta (None) en vez de guardarse."""
    def entero(v: Any, maximo: int) -> Optional[int]:
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            return None
        try:
            n = float(str(v).strip().replace(",", ".")) if isinstance(v, str) else float(v)
        except ValueError:
            return None
        return int(n) if n == n and 0 <= n <= maximo else None
    salida: Dict[str, Any] = {}
    if "antiguedad_meses" in nuevos:
        salida["antiguedad_meses"] = entero(nuevos["antiguedad_meses"], 720)
    if "tiene_deudas" in nuevos:
        salida["tiene_deudas"] = nuevos["tiene_deudas"] if isinstance(nuevos["tiene_deudas"], bool) else None
    if "deuda_mensual" in nuevos:
        salida["deuda_mensual"] = entero(nuevos["deuda_mensual"], 100_000_000)
    if salida.get("tiene_deudas") is False:
        salida["deuda_mensual"] = 0                      # dice que no tiene deudas: no paga nada al mes
    return salida


async def upsert_prospecto(
    *,
    telefono_e164: str,
    nombre: Optional[str] = None,
    rut: Optional[str] = None,
    rango_sueldo: Optional[str] = None,
    numero_integrantes: Optional[int] = None,
    proyecto_id: Optional[str] = None,
    estado: Optional[str] = None,
    paso: Optional[str] = None,
    ultimo_texto_entrante: Optional[str] = None,
    datos: Optional[Dict] = None,
    cliente_id: Optional[int] = None,
):
    row: Dict[str, Any] = {
        "telefono_e164": telefono_e164,
        "actualizado_en": _utc_now_iso(),
    }
    if nombre is not None:
        row["nombre"] = nombre
    if rut is not None:
        row["rut"] = rut
    if rango_sueldo is not None:
        row["rango_sueldo"] = rango_sueldo
    if numero_integrantes is not None:
        row["numero_integrantes"] = numero_integrantes
    if proyecto_id is not None:
        row["proyecto_id"] = proyecto_id
    if estado is not None:
        row["estado"] = estado
    if paso is not None:
        row["paso"] = paso
    if ultimo_texto_entrante is not None:
        row["ultimo_texto_entrante"] = ultimo_texto_entrante
        row["ultimo_entrante_en"]    = _utc_now_iso()
        row["pendiente_respuesta"]   = True   # el bot aún no ha respondido
    if datos is not None:
        row["datos"] = datos
    if cliente_id is not None:
        row["cliente_id"] = cliente_id

    data = await _supabase_request(
        "POST",
        "/Prospecto",
        params={"on_conflict": "telefono_e164"},
        json=row,
        extra_headers={"Prefer": "resolution=merge-duplicates,return=representation"},
    )
    if not data:
        return None
    return data[0]


async def actualizar_datos_prospecto(
    prospecto_id: str,
    nuevos_datos: Dict,
    siguiente_paso: Optional[str] = None,
    paso_origen: Optional[str] = None,
):
    rows = await _supabase_request(
        "GET",
        "/Prospecto",
        params={"id": f"eq.{prospecto_id}", "select": "datos,paso,opt_out,cliente_id,motivo_no_interesado,motivo_no_califica,quiere_contacto_ejecutivo"},
    )
    if not rows:
        return

    campos_columna: Dict[str, Any] = {}
    campos_blob:    Dict[str, Any] = {}
    nuevos_datos = {**nuevos_datos, **_limpiar_credito(nuevos_datos)}

    for k, v in nuevos_datos.items():
        if v is None:
            continue
        if k in _CAMPOS_COLUMNA_PROPIA:
            # opt_out: jamás se puede pasar de true a false automáticamente
            if k == "opt_out" and rows[0].get("opt_out") and not v:
                continue
            campos_columna[k] = v
        else:
            campos_blob[k] = v

    merged_blob = {**(rows[0].get("datos") or {}), **campos_blob}

    update: Dict[str, Any] = {
        "datos": merged_blob,
        "actualizado_en": _utc_now_iso(),
        **campos_columna,
    }
    if siguiente_paso:
        update["paso"]   = siguiente_paso
        update["estado"] = siguiente_paso
    if paso_origen:
        update["paso_origen_no_interesado"] = paso_origen

    await _supabase_request(
        "PATCH",
        "/Prospecto",
        params={"id": f"eq.{prospecto_id}"},
        json=update,
    )

    if campos_columna.get("quiere_contacto_ejecutivo") is True and not rows[0].get("quiere_contacto_ejecutivo"):          # lo pide AHORA (antes no): se guarda cuándo, para medir cuánto tardan en atenderlo
        try:
            await _supabase_request("PATCH", "/Prospecto", params={"id": f"eq.{prospecto_id}"}, json={"pidio_ejecutivo_en": _utc_now_iso()}, extra_headers={"Prefer": "return=minimal"})
        except Exception as e:                                # sin la columna (falta el SQL 2026-12-17_pidio_ejecutivo_en) o un fallo de la base: no se pierde nada más
            logger.warning("No se pudo guardar cuándo pidió ejecutivo (%s)", type(e).__name__)
    if siguiente_paso in cd.CIERRE_POR_PASO:                  # el bot detectó que no califica / no está interesado: estado + nota con el motivo + aviso al ejecutivo
        clave = "motivo_no_califica" if siguiente_paso == "NO_CALIFICA" else "motivo_no_interesado"
        await cd.cerrar_por_conversacion(rows[0].get("cliente_id"), siguiente_paso, campos_columna.get(clave) or rows[0].get(clave))
    if rows[0].get("paso") == "NO_INTERESADO" and siguiente_paso in ("BIENVENIDA", "SUBSIDIO"):
        await cd.nota_del_sistema(rows[0].get("cliente_id"), "Volvió a escribir y el bot retomó la conversación (estaba como «No interesado»). Revisa su estado.")
    if siguiente_paso in cd.ESTADO_POR_PASO:                  # la conversación avanzó: el estado de gestión del cliente avanza con ella (solo hacia adelante)
        await cd.avanzar_estado_automatico(rows[0].get("cliente_id"), cd.ESTADO_POR_PASO[siguiente_paso])

    if rows[0].get("cliente_id") and (siguiente_paso or campos_columna.get("quiere_contacto_ejecutivo") is not None):          # la temperatura sigue a la conversación (pidió ejecutivo → 99 al instante)
        asyncio.create_task(recalcular_cliente(rows[0]["cliente_id"]))

    if siguiente_paso == "DOCUMENTACION":
        asyncio.create_task(_notificar_interesado(prospecto_id))


async def obtener_prospecto_por_id(prospecto_id: str) -> Optional[Dict]:
    filas = await _supabase_request("GET", "/Prospecto", params={"id": f"eq.{prospecto_id}", "select": "*", "limit": "1"})
    return filas[0] if filas else None


async def _cambiar_proyecto_prospecto(
    prospecto_id: str, nuevo_proyecto_id: str, cliente_id: Optional[int]
) -> None:
    """Actualiza proyecto_id en Prospecto y en Cliente cuando el cliente confirma cambio."""
    await _supabase_request("PATCH", "/Prospecto",
        params={"id": f"eq.{prospecto_id}"},
        json={"proyecto_id": nuevo_proyecto_id})
    if cliente_id:
        await _supabase_request("PATCH", "/Cliente",
            params={"id": f"eq.{cliente_id}"},
            json={"proyecto_id": nuevo_proyecto_id})
