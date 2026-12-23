"""Documentos de un cliente (listar, reclasificar, subir, descargar, eliminar), vista previa y envío de la evaluación
hipotecaria por correo, y recordatorio por WhatsApp al celular del ejecutivo.

Movido desde main.py (Fase 6, tramo 3). Lo único que cambia del código de cada ruta es el decorador (@app → @router).
"""
import asyncio
import httpx
import re
import time
import logging
from app.clients.supabase import _supabase_request
from app.clients.supabase_auth import _get_usuario_actual
from app.core.autorizacion import exigir_cliente
from app.clients.supabase_storage import _descargar_documento_storage, _eliminar_documento_storage, subir_a_storage
from app.clients.whatsapp import detalle_error_meta, explicar_error_meta, send_whatsapp_template
from app.core.config import get_settings
from app.core.cuerpo_opcional import _cuerpo_opcional_ilegible
from app.core.errors import AppError, respuesta_error
from app.core.permisos import _solo_admin
from app.core.utilidades import _normalize_phone
from app.services.avisos import _notificar_recordatorio_estado
from app.services.clientes_datos import marcar_en_evaluacion, nota_del_sistema
from app.services.documentos import _CAMPOS_CALIFICACION, DOCUMENTOS_POR_TIPO, datos_de_documentos, documentos_pendientes
from app.services.documentos_prospecto import descartar_documento, falta_columna_descartado, insertar_documento, leer_documentos, obtener_documentos_prospecto, restaurar_documento
from app.services.evaluacion_email import CONDICION_LABEL, _enviar_email_evaluacion
from app.services import codeudor as cod
from app.services import evaluacion_programada as ep
from app.services import renta
from app.services import tipo_cliente
from app.services import seminuevos as sn
from app.services import recordatorios
from app.services.prospectos import actualizar_datos_prospecto, upsert_prospecto
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, File, Form, Request, Response, UploadFile
from typing import Dict, Optional

logger = logging.getLogger("wtsp_pita")

router = APIRouter()


async def _obtener_o_crear_prospecto(cliente_id: int) -> Optional[Dict]:
    """Retorna el prospecto del cliente. Si no existe, lo crea con los datos del Cliente."""
    prospectos = await _supabase_request(
        "GET", "/Prospecto",
        params={"cliente_id": f"eq.{cliente_id}", "select": "*", "limit": "1"},
    )
    if prospectos:
        return prospectos[0]

    # No existe — obtener datos del Cliente para crear el prospecto
    clientes = await _supabase_request(
        "GET", "/Cliente",
        params={"id": f"eq.{cliente_id}", "select": "*", "limit": "1"},
    )
    if not clientes:
        return None
    c = clientes[0]

    telefono = _normalize_phone(c.get("Telefono") or "")
    if not telefono:
        return None

    prospecto = await upsert_prospecto(
        telefono_e164=telefono,
        nombre=(c.get("Contacto") or "").strip() or None,
        rut=(c.get("Rut") or "").strip() or None,
        rango_sueldo=c.get("Tramo de renta") or None,
        proyecto_id=c.get("proyecto_id") or None,
        estado="SIN_CONTACTAR",
        cliente_id=cliente_id,
    )
    return prospecto


@router.get("/api/clientes/{cliente_id}/documentos")
async def api_documentos_cliente(cliente_id: int, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        prospectos = await _supabase_request(
            "GET", "/Prospecto",
            params={"cliente_id": f"eq.{cliente_id}", "select": "id", "limit": "1"},
        )
        if not prospectos:
            return []
        prospecto_id = prospectos[0]["id"]
        params = {"prospecto_id": f"eq.{prospecto_id}", "select": "id,tipo,nombre_archivo,url_storage,verificado,creado_en", "order": "creado_en.desc"}
        if request.query_params.get("descartados") == "1" and _solo_admin(perfil):       # administración puede ver también los quitados (respaldo)
            try:
                return await leer_documentos({**params, "select": params["select"] + ",descartado_en,descartado_por"}, solo_activos=False)
            except Exception as e:
                if not falta_columna_descartado(e):
                    raise
        return await leer_documentos(params)
    except Exception as e:
        return respuesta_error(e, contexto="api_documentos_cliente")


@router.post("/api/clientes/{cliente_id}/documentos/{doc_id}/descartar")
async def api_descartar_documento(cliente_id: int, doc_id: str, request: Request):
    """«Quita» el documento de su espacio para poder subir otro en su lugar. NO lo borra: el archivo y su registro quedan de respaldo (solo deja de contar y de adjuntarse). Quien trabaja el cliente puede hacerlo."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        prospectos = await _supabase_request("GET", "/Prospecto", params={"cliente_id": f"eq.{cliente_id}", "select": "id", "limit": "1"}) or []
        if not prospectos:
            return Response(content="Documento no encontrado", status_code=404)
        docs = await leer_documentos({"id": f"eq.{doc_id}", "prospecto_id": f"eq.{prospectos[0]['id']}", "select": "id,nombre_archivo,tipo", "limit": "1"})
        if not docs:
            return Response(content="Documento no encontrado", status_code=404)
        try:
            await descartar_documento(doc_id, perfil["id"])
        except Exception as e:
            if falta_columna_descartado(e):
                return Response(content="Quitar documentos aún no está activado. Avisa al equipo de TI.", status_code=503, media_type="text/plain")
            raise
        await nota_del_sistema(cliente_id, f"Documento quitado por {perfil.get('nombre') or 'un usuario'}: «{docs[0].get('nombre_archivo') or docs[0].get('tipo')}». Queda de respaldo.", autor="Sistema")
        return {"ok": True}
    except Exception as e:
        return respuesta_error(e, contexto="api_descartar_documento")


TIPOS_VALIDOS = {
    "liquidacion_sueldo", "certificado_afp", "carnet_identidad",
    "antiguedad_laboral", "libreta_ahorro", "informe_deudas", "otro",
    "cedula_complementador", "liquidaciones_complementador",
    "certificado_afp_complementador", "antiguedad_laboral_complementador", "informe_deudas_complementador",
    "certificado_rsh", "carpeta_tributaria_sii", "declaracion_anual_impuestos",
    "carpeta_tributaria_personal", "formulario_29", "pago_f29", "inicio_actividades", "aceptacion_declaraciones",
}


# Tipos que un ejecutivo puede asignar manualmente a un documento ya recibido
# (incluye todos los que el clasificador automático puede requerir, más "otro"
# para revertir una reclasificación por error).
TIPOS_DOCUMENTO_RECLASIFICABLES: Dict[str, str] = {
    "carnet_identidad":             "Cédula de identidad",
    "certificado_afp":              "Certificado de AFP",
    "certificado_rsh":              "Certificado RSH",
    "liquidacion_sueldo":           "Liquidación de sueldo",
    "antiguedad_laboral":           "Antigüedad laboral",
    "carpeta_tributaria_sii":       "Carpeta tributaria SII",
    "declaracion_anual_impuestos":  "Declaraciones anuales de impuesto (F22)",
    "carpeta_tributaria_personal":  "Carpeta tributaria de persona natural",
    "formulario_29":                "Formularios 29 (últimos 12 meses)",
    "pago_f29":                     "Pagos de F29 (últimos 6 meses)",
    "inicio_actividades":           "Inicio de actividades en el SII",
    "aceptacion_declaraciones":     "Aceptación de las declaraciones anuales",
    "libreta_ahorro":               "Cartola / libreta de ahorro",
    "cedula_complementador":               "Cédula del complementador",
    "liquidaciones_complementador":        "Liquidaciones del complementador",
    "certificado_afp_complementador":      "Certificado de AFP del complementador",
    "antiguedad_laboral_complementador":   "Antigüedad laboral del complementador",
    "informe_deudas_complementador":       "Informe de deudas CMF del complementador",
    "informe_deudas":               "Informe de deudas",
    "otro":                         "Sin clasificar",
}


@router.patch("/api/clientes/{cliente_id}/documentos/{doc_id}/tipo")
async def api_reclasificar_documento(cliente_id: int, doc_id: str, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        body = await request.json()
        nuevo_tipo = (body.get("tipo") or "").strip()
        if nuevo_tipo not in TIPOS_DOCUMENTO_RECLASIFICABLES:
            return Response(content=f"Tipo inválido: {nuevo_tipo}", status_code=400)

        prospectos = await _supabase_request(
            "GET", "/Prospecto",
            params={
                "cliente_id": f"eq.{cliente_id}",
                "select": "id,paso,nombre,datos," + ",".join(_CAMPOS_CALIFICACION),
                "limit": "1",
            },
        ) or []
        if not prospectos:
            return Response(content="Cliente sin conversación asociada", status_code=404)
        prospecto    = prospectos[0]
        prospecto_id = prospecto["id"]

        doc_existente = await _supabase_request(
            "GET", "/Documento",
            params={"id": f"eq.{doc_id}", "prospecto_id": f"eq.{prospecto_id}", "select": "id", "limit": "1"},
        ) or []
        if not doc_existente:
            return Response(content="Documento no encontrado", status_code=404)

        await _supabase_request(
            "PATCH", f"/Documento?id=eq.{doc_id}",
            json={"tipo": nuevo_tipo},
            extra_headers={"Prefer": "return=minimal"},
        )

        docs_recibidos     = await obtener_documentos_prospecto(prospecto_id)
        datos_calificacion = datos_de_documentos(prospecto)
        pendientes          = documentos_pendientes(docs_recibidos, datos_calificacion)

        if not pendientes:
            if prospecto.get("paso") != "DOCS_RECIBIDOS":
                await actualizar_datos_prospecto(prospecto_id, {}, "DOCS_RECIBIDOS")
            asyncio.create_task(_notificar_recordatorio_estado(
                cliente_id=cliente_id,
                nombre_cliente=prospecto.get("nombre") or "Cliente",
                tipo="docs_completos",
            ))

        return {"ok": True, "tipo": nuevo_tipo, "pendientes": pendientes}
    except Exception as e:
        return respuesta_error(e, contexto="api_reclasificar_documento")


@router.put("/api/clientes/{cliente_id}/tipo-cliente")
async def api_guardar_tipo_cliente(cliente_id: int, request: Request):
    """Una persona del equipo corrige el tipo de cliente (dependiente, independiente o Fuerzas Armadas): queda en la ficha y desde ahí el bot, la evaluación y la cotización piden la lista de ese tipo.
    Manda por sobre lo que el cliente dijo en el chat (``tipo_trabajo``)."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        cuerpo = await request.json()
        tipo = (cuerpo.get("tipo") or "").strip() if isinstance(cuerpo, dict) else ""
        if tipo not in DOCUMENTOS_POR_TIPO:
            return Response(content="Elige el tipo de cliente de la lista.", status_code=400)
        guardado = await tipo_cliente.guardar(cliente_id, tipo, perfil.get("nombre"))
        if not guardado:
            return Response(content="Cliente no encontrado o sin teléfono", status_code=404)
        return {"ok": True, "tipo": tipo, "cambio": guardado["cambio"]}
    except Exception as e:
        return respuesta_error(e, contexto="api_guardar_tipo_cliente")


@router.post("/api/clientes/{cliente_id}/documentos/upload")
async def api_upload_documento(
    cliente_id: int,
    request: Request,
    file: UploadFile = File(...),
    tipo: str = Form(...),
):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    if tipo not in TIPOS_VALIDOS:
        return Response(content=f"Tipo inválido: {tipo}", status_code=400)

    try:
        prospecto = await _obtener_o_crear_prospecto(cliente_id)
        if not prospecto:
            return Response(content="Cliente no encontrado o sin teléfono", status_code=404)

        prospecto_id = prospecto["id"]
        file_bytes   = await file.read()
        mime_type    = file.content_type or "application/octet-stream"

        # Nombre único para evitar colisiones
        ts            = int(datetime.now(timezone.utc).timestamp() * 1000)
        nombre_seguro = file.filename.replace(" ", "_") if file.filename else f"doc_{ts}"
        nombre_final  = f"{tipo}_{ts}_{nombre_seguro}"

        url_storage = await subir_a_storage(
            file_bytes=file_bytes,
            nombre_archivo=nombre_final,
            prospecto_id=prospecto_id,
            mime_type=mime_type,
        )

        # Desde aquí el archivo ya está en Storage: si algo falla antes de dejar su registro, se DESHACE todo (se borra el archivo y el documento anterior vuelve a estar vigente). Antes quedaba el
        # archivo suelto (sin registro) y, como el CRM muestra el error, el ejecutivo reintentaba y se acumulaban copias (49 archivos sueltos al 2026-12-17).
        reemplazado_id = None
        try:
            # Reemplazar si ya existe un doc del mismo tipo para este prospecto
            existente = await leer_documentos({"prospecto_id": f"eq.{prospecto_id}", "tipo": f"eq.{tipo}", "limit": "1"})
            reemplazo_en_sitio = False
            if existente:
                try:
                    await descartar_documento(existente[0]["id"], perfil["id"])      # el anterior queda de respaldo y el nuevo ocupa su lugar
                    reemplazado_id = existente[0]["id"]
                except Exception as e:
                    if not falta_columna_descartado(e):
                        raise
                    reemplazo_en_sitio = True                                        # todavía sin el SQL: se reemplaza como siempre
            if existente and reemplazo_en_sitio:
                doc_id = existente[0]["id"]
                doc = await _supabase_request("PATCH", f"/Documento?id=eq.{doc_id}",
                    json={"nombre_archivo": file.filename or nombre_final,
                          "url_storage": url_storage, "mime_type": mime_type},
                    extra_headers={"Prefer": "return=representation"})
                doc = doc[0] if isinstance(doc, list) and doc else {}
            else:
                doc = await insertar_documento(
                    prospecto_id=prospecto_id,
                    tipo=tipo,
                    nombre_archivo=file.filename or nombre_final,
                    url_storage=url_storage,
                    mime_type=mime_type,
                )
                if not doc.get("id"):                                                # la base no devolvió el registro: no hay forma de saber que quedó guardado
                    raise RuntimeError("La base no confirmó el registro del documento")
        except Exception:
            if reemplazado_id:
                try:
                    await restaurar_documento(reemplazado_id)                        # el documento anterior sigue vigente
                except Exception:
                    logger.warning("No se pudo restaurar el documento %s tras un fallo al subir su reemplazo", reemplazado_id)
            try:
                await _eliminar_documento_storage(url_storage)                       # no queda un archivo sin registro
            except Exception:
                logger.warning("No se pudo borrar el archivo huérfano de un fallo al subir (%s)", url_storage)
            raise

        return {"ok": True, "documento": doc, "prospecto_id": prospecto_id}

    except Exception as e:
        return respuesta_error(e, contexto="api_upload_documento")


@router.get("/api/clientes/{cliente_id}/documentos/{doc_id}/descargar")
async def api_descargar_documento(cliente_id: int, doc_id: str, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        # Verificar que el doc pertenece al cliente correcto
        prospectos = await _supabase_request("GET", "/Prospecto",
            params={"cliente_id": f"eq.{cliente_id}", "select": "id", "limit": "1"})
        prospecto_id = prospectos[0]["id"] if prospectos else None
        if not prospecto_id:
            return Response(content="Documento no encontrado", status_code=404)
        docs = await _supabase_request("GET", "/Documento",
            params={
                "id": f"eq.{doc_id}",
                "prospecto_id": f"eq.{prospecto_id}",
                "select": "id,nombre_archivo,url_storage,mime_type",
                "limit": "1",
            })
        if not docs:
            return Response(content="Documento no encontrado", status_code=404)
        doc = docs[0]
        if not doc.get("url_storage"):          # el registro existe pero el archivo no llegó a guardarse (falló la subida): se dice claro en vez de un error genérico
            return Response(content="Este documento quedó registrado pero su archivo no se guardó. Pídele al cliente que lo envíe de nuevo.", status_code=404, media_type="text/plain")
        file_bytes = await _descargar_documento_storage(doc["url_storage"])
        mime = doc.get("mime_type") or "application/octet-stream"
        nombre = re.sub(r'[^\w\-_\. ]', '_', doc.get("nombre_archivo") or "documento")
        return Response(
            content=file_bytes,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
        )
    except Exception as e:
        return respuesta_error(e, contexto="api_descargar_documento")


@router.delete("/api/clientes/{cliente_id}/documentos/{doc_id}")
async def api_eliminar_documento(cliente_id: int, doc_id: str, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    if not _solo_admin(perfil):
        return Response(content="Solo administradores", status_code=403)
    try:
        prospectos = await _supabase_request("GET", "/Prospecto",
            params={"cliente_id": f"eq.{cliente_id}", "select": "id", "limit": "1"}) or []
        prospecto_id = prospectos[0]["id"] if prospectos else None
        if not prospecto_id:
            return Response(content="Documento no encontrado", status_code=404)

        docs = await _supabase_request("GET", "/Documento",
            params={
                "id": f"eq.{doc_id}",
                "prospecto_id": f"eq.{prospecto_id}",
                "select": "id,url_storage",
                "limit": "1",
            }) or []
        if not docs:
            return Response(content="Documento no encontrado", status_code=404)
        doc = docs[0]

        if doc.get("url_storage"):
            try:
                await _eliminar_documento_storage(doc["url_storage"])
            except Exception:
                logger.warning("No se pudo eliminar archivo de storage para documento %s", doc_id)

        await _supabase_request("DELETE", "/Documento",
            params={"id": f"eq.{doc_id}"}, extra_headers={"Prefer": "return=minimal"})
        return {"ok": True}
    except Exception as e:
        return respuesta_error(e, contexto="api_eliminar_documento")


@router.get("/api/clientes/{cliente_id}/preview-evaluacion")
async def api_preview_evaluacion(cliente_id: int, request: Request):
    """Devuelve los datos que se incluirán en el correo de evaluación, sin enviarlo."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado

    clientes = await _supabase_request("GET", "/Cliente",
        params={"id": f"eq.{cliente_id}", "select": "*", "limit": "1"})
    if not clientes:
        return Response(content="Cliente no encontrado", status_code=404)
    c = clientes[0]

    proyecto_id = c.get("proyecto_id")
    # EjecutivoBancario.proyecto: si coincide con el proyecto del cliente, se filtra a ese
    # proyecto; si está vacío, el ejecutivo es global (aparece en todos los proyectos).
    # ProyectoEjecutivo: proyectos ADICIONALES para un ejecutivo que ya tiene su
    # proyecto principal en EjecutivoBancario.proyecto (o es global).
    todos_raw = await _supabase_request("GET", "/EjecutivoBancario",
        params={"disponible": "eq.true", "select": "id,email,ejecutivo,proyecto"}) or []
    ejs_proyecto = [
        {"id": e["id"], "email": e["email"], "nombre": e.get("ejecutivo") or e["email"]}
        for e in todos_raw
        if e.get("email") and proyecto_id and str(e.get("proyecto")) == str(proyecto_id)
    ]
    ejs_globales = [
        {"id": e["id"], "email": e["email"], "nombre": e.get("ejecutivo") or e["email"]}
        for e in todos_raw
        if e.get("email") and not e.get("proyecto")
    ]
    ejs_adicionales = []
    if proyecto_id:
        pe_rows = await _supabase_request("GET", "/ProyectoEjecutivo",
            params={"proyecto_id": f"eq.{proyecto_id}", "select": "ejecutivo_id"}) or []
        ids_adicionales = {r["ejecutivo_id"] for r in pe_rows}
        ejs_adicionales = [
            {"id": e["id"], "email": e["email"], "nombre": e.get("ejecutivo") or e["email"]}
            for e in todos_raw
            if e.get("email") and e["id"] in ids_adicionales
        ]
    # Combinar sin duplicados
    ids_vistos: set = set()
    ejecutivos = []
    for e in ejs_proyecto + ejs_globales + ejs_adicionales:
        if e["id"] not in ids_vistos:
            ids_vistos.add(e["id"])
            ejecutivos.append(e)

    prospectos = await _supabase_request("GET", "/Prospecto",
        params={"cliente_id": f"eq.{cliente_id}", "select": "id", "limit": "1"}) or []
    docs = []
    if prospectos:
        docs = await leer_documentos({"prospecto_id": f"eq.{prospectos[0]['id']}", "select": "tipo,nombre_archivo"})

    proyecto_nombre     = "No registrado"
    proyecto_ubicacion  = "No registrada"
    inmobiliaria_nombre = "No registrada"
    valor_uf: float | None = None
    monto_subsidio: float | None = None
    entrega_label = "Futura"
    proyecto_fila: dict = {}
    condicion_propiedad = "nueva"

    if c.get("proyecto_id"):
        proy = await _supabase_request("GET", "/Proyecto",
            params={"id": f"eq.{c['proyecto_id']}",
                    "select": "nombre,ubicacion,condicion_propiedad,datos_externos,Inmobiliaria(nombre)",
                    "limit": "1"})
        if proy:
            p = proy[0]
            proyecto_fila = p
            proyecto_nombre    = p.get("nombre") or "No registrado"
            proyecto_ubicacion = p.get("ubicacion") or "No registrada"
            condicion_propiedad = p.get("condicion_propiedad") or "nueva"
            inm = (p.get("Inmobiliaria") or {})
            inmobiliaria_nombre = inm.get("nombre") or "No registrada"

        # Usar la tipología + etapa específica asignada al cliente
        if c.get("etapa_tipologia_id"):
            et_rows = await _supabase_request("GET", "/EtapaTipologia",
                params={
                    "id": f"eq.{c['etapa_tipologia_id']}",
                    "select": "Tipologia(valor_uf,monto_subsidio),Etapa(estado)",
                    "limit": "1",
                })
            if et_rows:
                tip   = et_rows[0].get("Tipologia") or {}
                etapa = et_rows[0].get("Etapa") or {}
                if tip.get("valor_uf") is not None:
                    valor_uf = float(tip["valor_uf"])
                if tip.get("monto_subsidio") is not None:
                    monto_subsidio = float(tip["monto_subsidio"])
                if etapa.get("estado"):
                    entrega_label = "Inmediata" if etapa["estado"] == "entrega_inmediata" else "Futura"

    sufijo_asunto = f"Entrega {entrega_label}"
    if sn.es_semi(proyecto_fila):                       # una semi-nueva arrendada nunca dice «Entrega Inmediata»
        entrega_label, sufijo_asunto = sn.etiqueta_evaluacion(proyecto_fila)

    ahorro_uf = c.get("ahorro_uf")
    ahorro_f  = float(ahorro_uf) if ahorro_uf is not None else None
    monto_credito = (
        round(valor_uf - (monto_subsidio or 0) - ahorro_f, 2)
        if (valor_uf is not None and ahorro_f is not None) else None
    )

    NOMBRES_TIPO = {
        "liquidacion_sueldo": "Liquidación de sueldo",
        "certificado_afp": "Certificado AFP",
        "carnet_identidad": "Cédula de identidad",
        "libreta_ahorro": "Libreta de ahorro",
        "informe_deudas": "Informe de deudas",
        "antiguedad_laboral": "Antigüedad laboral",
        "cedula_complementador": "Cédula del codeudor",
        "liquidaciones_complementador": "Liquidaciones del codeudor",
        "certificado_afp_complementador": "Certificado AFP del codeudor",
        "antiguedad_laboral_complementador": "Antigüedad laboral del codeudor",
        "informe_deudas_complementador": "Informe de deudas CMF del codeudor",
        "certificado_rsh": "Certificado RSH",
        "carpeta_tributaria_sii": "Carpeta tributaria para créditos del SII",
        "carpeta_tributaria_personal": "Carpeta tributaria de persona natural",
        "declaracion_anual_impuestos": "Declaraciones anuales de impuesto (F22)",
        "formulario_29": "Formularios 29 (últimos 12 meses)",
        "pago_f29": "Pagos de F29 (últimos 6 meses)",
        "inicio_actividades": "Inicio de actividades en el SII",
        "aceptacion_declaraciones": "Aceptación de las declaraciones anuales",
        "otro": "Otro documento",
    }
    from collections import Counter
    conteo = Counter(d.get("tipo", "otro") for d in docs)
    docs_resumen = [
        {"tipo": NOMBRES_TIPO.get(t, t), "cantidad": n}
        for t, n in conteo.items()
    ]

    alias = perfil.get("email_alias") or perfil.get("correo") or (get_settings().email_admin or "")
    rut = c.get("Rut") or "—"
    return {
        "remitente": alias,
        "ejecutivos": ejecutivos,
        "asunto": f"Evaluación Hipotecaria {rut} – Proyecto {proyecto_nombre} {sufijo_asunto}",
        "rut_requerido": not str(c.get("Rut") or "").strip(),
        "ahorro_requerido": ahorro_uf is None,
        "tipologia_requerida": not bool(c.get("etapa_tipologia_id")),
        "cliente": {
            "nombre":        (c.get("Contacto") or "Sin nombre").strip(),
            "rut":           rut,
            "telefono":      c.get("Telefono") or "—",
            "correo":        (c.get("Correo") or "").strip() or None,
            "condicion":     CONDICION_LABEL.get(condicion_propiedad, condicion_propiedad),
            "renta":         c.get("Tramo de renta") or "—",
            "proyecto":      proyecto_nombre,
            "direccion":     proyecto_ubicacion,
            "inmobiliaria":  inmobiliaria_nombre,
            "entrega":       entrega_label,
            "valor_uf":      valor_uf,
            "monto_subsidio": monto_subsidio,
            "ahorro_uf":     ahorro_f,
            "monto_credito": monto_credito,
        },
        "renta": await renta.del_proyecto(c.get("proyecto_id"), proyecto_fila, valor_uf),
        "codeudor": cod.para_mostrar(await cod.leer(cliente_id)),
        "documentos": docs_resumen,
        "total_docs": len(docs),
    }


_evaluaciones_en_curso: Dict[int, float] = {}


_EVAL_LOCK_TIMEOUT_SEG = 30  # válvula de seguridad si algo deja el lock colgado


@router.post("/api/clientes/{cliente_id}/enviar-evaluacion")
async def api_enviar_evaluacion(cliente_id: int, request: Request):
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado

    ahora = time.monotonic()
    en_curso_desde = _evaluaciones_en_curso.get(cliente_id)
    if en_curso_desde is not None and (ahora - en_curso_desde) < _EVAL_LOCK_TIMEOUT_SEG:
        return Response(
            content="Ya se está enviando una evaluación para este cliente, espera unos segundos.",
            status_code=409, media_type="text/plain")
    _evaluaciones_en_curso[cliente_id] = ahora
    try:
        body: dict = {}
        try:
            body = await request.json()
        except Exception as e_body:
            _cuerpo_opcional_ilegible(request, "api_enviar_evaluacion", e_body)
        ejecutivos_emails = body.get("ejecutivos") or None
        nota = (body.get("nota") or "").strip()[:500] or None
        programar = body.get("programar")
        if programar is not None:                       # «Enviar en horario laboral» o a una fecha y hora: queda programada y la manda el ciclo de cada minuto
            if not isinstance(programar, dict):
                raise AppError("Elige cuándo enviar la evaluación.", 400)
            ahora_utc = datetime.now(timezone.utc)
            modo = programar.get("modo")
            if modo == "laboral":
                momento = ep.proxima_apertura(ahora_utc)
            elif modo == "fecha":
                momento = ep.momento_elegido(programar.get("fecha"), programar.get("hora"), ahora_utc)
            else:
                raise AppError("Elige cuándo enviar la evaluación.", 400)
            if momento > ahora_utc + ep.MARGEN:
                await ep.validar(cliente_id, ejecutivos_emails)
                await ep.programar(cliente_id, perfil["id"], momento, ejecutivos_emails, nota)
                return {"ok": True, "programada": True, "enviar_en": momento.isoformat(), "cuando": ep.texto_momento(momento)}
            # ya estamos en horario laboral (o la hora es ahora mismo): se envía al tiro, como siempre
        result = await _enviar_email_evaluacion(
            cliente_id, usuario=perfil, ejecutivos_emails=ejecutivos_emails, nota=nota
        )
        estado = await marcar_en_evaluacion(cliente_id)             # el correo ya salió: el cliente pasa a «En evaluación» (si no está más adelante)
        return {"ok": True, **result, "estado_gestion": estado}
    except Exception as e:
        return respuesta_error(e, contexto="api_enviar_evaluacion")
    finally:
        _evaluaciones_en_curso.pop(cliente_id, None)


@router.get("/api/clientes/{cliente_id}/evaluacion-programada")
async def api_estado_evaluacion_programada(cliente_id: int, request: Request):
    """Si este cliente tiene una evaluación programada pendiente (o falló la última), y si la programación está disponible."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        return await ep.estado_de(cliente_id)
    except Exception as e:
        return respuesta_error(e, contexto="api_estado_evaluacion_programada")


@router.delete("/api/clientes/{cliente_id}/evaluacion-programada")
async def api_cancelar_evaluacion_programada(cliente_id: int, request: Request):
    """Cancela la evaluación programada pendiente de este cliente."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        await ep.cancelar(cliente_id)
        return {"ok": True}
    except Exception as e:
        return respuesta_error(e, contexto="api_cancelar_evaluacion_programada")


TEMPLATE_RECORDATORIO_WA = get_settings().template_recordatorio_wa


@router.get("/api/clientes/{cliente_id}/codeudor")
async def api_leer_codeudor(cliente_id: int, request: Request):
    """El codeudor guardado de este cliente (o ``null``) y las relaciones que se pueden elegir."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    return {"codeudor": await cod.leer(cliente_id), "relaciones": [{"valor": k, "etiqueta": v} for k, v in cod.RELACIONES.items()]}


@router.put("/api/clientes/{cliente_id}/codeudor")
async def api_guardar_codeudor(cliente_id: int, request: Request):
    """Guarda el codeudor (``{"codeudor": {nombre, apellido, relacion}}``) o lo quita (``{"codeudor": null}``)."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        cuerpo = await request.json()
    except ValueError:
        return Response(content="No se pudo leer la solicitud.", status_code=400, media_type="text/plain")
    try:
        limpio = cod.limpiar(cuerpo.get("codeudor") if isinstance(cuerpo, dict) else None)
        prospecto = await _obtener_o_crear_prospecto(cliente_id)
        if not prospecto:
            return Response(content="El cliente no existe o no tiene teléfono.", status_code=404, media_type="text/plain")
        await cod.guardar(prospecto, limpio)
        return {"ok": True, "codeudor": limpio}
    except Exception as e:
        return respuesta_error(e, contexto="api_guardar_codeudor")


@router.post("/api/clientes/{cliente_id}/recordatorio-wa")
async def api_recordatorio_wa(cliente_id: int, request: Request):
    """Envía una plantilla WA al número personal (celular) del ejecutivo recordándole contactar a un cliente específico
    (la misma plantilla de los avisos automáticos: cliente, motivo/próxima acción y proyecto)."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    celular = _normalize_phone(perfil.get("celular") or "")
    if not celular:
        return Response(content="Tu perfil no tiene número celular configurado", status_code=400)
    try:
        body   = await request.json()
        motivo = (body.get("motivo") or "Sin motivo especificado").strip()
        if body.get("hora") not in (None, ""):                      # recordatorio con hora: el aviso se programa (hora de la acción menos X minutos); si ya llegó la hora, sale ahora
            enviar_en = recordatorios.momento_del_aviso(body.get("fecha"), body.get("hora"), body.get("minutos_antes"))
            if enviar_en is None:
                return Response(content="La fecha, la hora o los minutos de aviso no son válidos", status_code=400, media_type="text/plain")
            if enviar_en > datetime.now(timezone.utc) + timedelta(seconds=30):
                try:
                    await recordatorios.programar(cliente_id, perfil["id"], enviar_en, motivo)
                except Exception as e:
                    logger.warning("Recordatorio programado | no se pudo guardar el aviso (%s)", type(e).__name__)
                    return Response(content="No pudimos programar el aviso por WhatsApp ahora. Inténtalo de nuevo en unos minutos.", status_code=503, media_type="text/plain")
                return {"ok": True, "programado": True, "enviar_en": enviar_en.astimezone(recordatorios.TZ).isoformat()}
        rows   = await _supabase_request("GET", "/Cliente",
            params={"id": f"eq.{cliente_id}", "select": "Contacto,Telefono,Proyecto(nombre)", "limit": "1"})
        if not rows:
            return Response(content="Cliente no encontrado", status_code=404)
        c       = rows[0]
        nombre  = (c.get("Contacto") or "—").strip()
        proyecto = ((c.get("Proyecto") or {}).get("nombre") or "Sin proyecto").strip()
        motivo = " ".join(motivo.split())[:150] or "Sin motivo especificado"        # una variable de plantilla no admite saltos de línea ni tabulaciones
        await send_whatsapp_template(
            to=celular,
            template_name=TEMPLATE_RECORDATORIO_WA,
            language_code="es_CL",
            body_text_params=[nombre, motivo, proyecto],      # la plantilla de los avisos: {{1}} cliente, {{2}} qué hacer, {{3}} proyecto
        )
        return {"ok": True}
    except httpx.HTTPStatusError as e:
        codigo, mensaje_meta = detalle_error_meta(e)
        logger.warning("Recordatorio WA | Meta rechazó la plantilla %s: código %s: %s", TEMPLATE_RECORDATORIO_WA, codigo, mensaje_meta)
        explicacion = explicar_error_meta(e, TEMPLATE_RECORDATORIO_WA)
        if explicacion:
            return Response(content=explicacion, status_code=502, media_type="text/plain")
        return respuesta_error(e, contexto="api_recordatorio_wa")
    except Exception as e:
        return respuesta_error(e, contexto="api_recordatorio_wa")


@router.delete("/api/clientes/{cliente_id}/recordatorio-wa")
async def api_cancelar_recordatorio_wa(cliente_id: int, request: Request):
    """Cancela el aviso por WhatsApp programado (pendiente) de este cliente para la persona que llama; se usa al quitar o cambiar un recordatorio."""
    perfil = await _get_usuario_actual(request)
    if not perfil:
        return Response(content="Unauthorized", status_code=401)
    denegado = await exigir_cliente(perfil, cliente_id)
    if denegado:
        return denegado
    try:
        await recordatorios.cancelar(cliente_id, perfil["id"])
    except Exception as e:
        logger.warning("Recordatorio programado | no se pudo cancelar el aviso (%s)", type(e).__name__)      # sin la tabla no hay nada que cancelar
    return {"ok": True}

