"""Importación de clientes desde un CSV: el generador que va emitiendo el progreso en vivo (eventos ``data: {...}``) mientras crea
los clientes, detecta duplicados y junta los errores por fila. Soporta el formato SERVIU y el formato general con columna de proyecto.

Extraído de ``api_importar_clientes`` (Fase 6, tramo 3, lote L8): el cuerpo del generador es el mismo; solo sale de la ruta y recibe
como parámetros lo que antes tomaba del entorno de la ruta.
"""
import asyncio
import csv
import io
import json
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from typing import Any, Dict, List, Optional

from app.clients.supabase import _supabase_request
from app.core.errors import mensaje_publico
from app.core.utilidades import _norm_row, _norm_row_keys, _normalize_phone
from app.services import duplicados as dup
from app.services.carga_clientes import asignador
from app.services.clientes_datos import ESTADOS_NO_REASIGNABLES
from app.services.aviso_leads_nuevos import avisar as avisar_leads_nuevos
from app.services.proyectos import _buscar_id_proyecto

logger = logging.getLogger("wtsp_pita")
_TZ_CHILE = ZoneInfo("America/Santiago")

LISTA_MAX = 1000       # tope de la lista de la revisión previa
TAMANO_PAQUETE = 50      # clientes que se crean de una vez (una sola consulta a la base); si un paquete falla se reintenta fila por fila
_PREFER = {"Prefer": "return=representation"}


def _puede_usar(acceso, proyecto) -> bool:
    """¿Este proyecto está entre los que el ejecutivo tiene asignados (directo o por su inmobiliaria)? Mismo criterio de ``exigir_proyecto``."""
    if str(proyecto.get("id")) in acceso["proyectos"]:
        return True
    return proyecto.get("inmobiliaria_id") is not None and str(proyecto["inmobiliaria_id"]) in acceso["inmobiliarias"]


def acceso_de(perfil):
    """Lo que el ejecutivo puede usar, para ``importar_clientes_stream``; ``None`` si es administración (cualquier proyecto)."""
    from app.core.permisos import _solo_admin
    if _solo_admin(perfil):
        return None
    return {"proyectos": {str(p) for p in (perfil.get("proyecto_ids") or []) if p is not None}, "inmobiliarias": {str(i) for i in (perfil.get("inmobiliaria_ids") or []) if i is not None}}


LOTE_RECOTIZADOS = 150


async def marcar_recotizados(ids: List[Any], lote_carga: str = "") -> None:
    """Los clientes que YA existían y vuelven a venir en una carga volvieron a cotizar: es interés renovado. Se les anota ``recotizo_en`` (la temperatura lo usa) y una nota del sistema.
    Es de «mejor esfuerzo»: si falla (por ejemplo, la columna aún no existe) se registra y la carga sigue igual."""
    ids = sorted({int(i) for i in ids if str(i).lstrip("-").isdigit()})
    if not ids:
        return
    ahora = datetime.now(timezone.utc)
    texto = f"Volvió a cotizar: apareció de nuevo en una carga de Excel el {ahora.astimezone(_TZ_CHILE).strftime('%d-%m-%Y')}."
    for i in range(0, len(ids), LOTE_RECOTIZADOS):
        lote = ids[i:i + LOTE_RECOTIZADOS]
        try:
            await _supabase_request("PATCH", "/Cliente", params={"id": f"in.({','.join(str(x) for x in lote)})"}, json={"recotizo_en": ahora.isoformat()}, extra_headers={"Prefer": "return=minimal"})
        except Exception as e:
            logger.warning("Carga | no se pudo marcar a %d clientes como «volvió a cotizar» (%s)", len(lote), type(e).__name__)
            continue
        try:
            await _supabase_request("POST", "/NotaCliente", json=[{"cliente_id": c, "autor_nombre": "Sistema", "texto": texto} for c in lote], extra_headers={"Prefer": "return=minimal"})
        except Exception as e:
            logger.warning("Carga | no se pudieron dejar las notas de «volvió a cotizar» de %d clientes (%s)", len(lote), type(e).__name__)


async def importar_clientes_stream(*, text, delimiter, is_serviu, empresa_id, proyecto_id, usuario_id, lote_carga, total, reparto=None, simular=False, acceso=None, actor_id=None, reasignar=False):
    """``reparto`` = [(usuario_id, cantidad)…]: los clientes creados se asignan en bloques seguidos, en el orden del archivo (sin reparto, todos a ``usuario_id``).
    ``acceso`` = ``None`` (administración: cualquier proyecto) o ``{"proyectos": {...}, "inmobiliarias": {...}}`` con los ids que el ejecutivo puede usar: una fila que apunte (por el nombre de la
    columna «Proyecto») a otro proyecto se rechaza con su propio mensaje.
    ``simular=True`` hace todo menos escribir: es la revisión previa del archivo (cuántos se cargarían, a qué proyectos, cuántos duplicados y errores).
    Duplicados (teléfono que ya existe): solo administración (``acceso is None``) reasigna, solo los que llevan 7 días o más sin ningún cambio y solo si lo pidió (``reasignar=True``: confirmó la lista que le mostró la revisión
    previa); sin eso se quedan con su ejecutivo. La revisión previa (``simular=True``) calcula y devuelve esa lista (``lista_reasignan``). Una persona que no es de administración recibe «cliente ya asignado: solicita al
    administrador revisar el caso» y no se toca nada (ver ``app/services/duplicados.py``). ``actor_id`` = quien sube el archivo."""
    try:
        proyecto_params: Dict[str, str] = {"select": "id,nombre,nombres_csv,inmobiliaria_id"}
        if empresa_id:
            inmobiliarias = await _supabase_request(
                "GET", "/Inmobiliaria",
                params={"empresa_id": f"eq.{empresa_id}", "select": "id"},
            ) or []
            inm_ids = ",".join(str(i["id"]) for i in inmobiliarias)
            if inm_ids:
                proyecto_params["inmobiliaria_id"] = f"in.({inm_ids})"
        todos_proyectos = await _supabase_request(
            "GET", "/Proyecto", params=proyecto_params,
        ) or []

        # Extraer teléfonos del CSV (primera pasada, sin I/O)
        phones_csv: set = set()
        for row in csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter):
            if is_serviu:
                nrow = _norm_row_keys(row)
                tel_raw = (nrow.get("movil") or nrow.get("fonodomicilio") or
                           nrow.get("fonotrabajo") or "").strip()
            else:
                tel_raw = (_norm_row(row).get("telefono") or "").strip()
            tel = _normalize_phone(tel_raw)
            if tel:
                phones_csv.add(tel)

        # Solo los teléfonos que vienen en el archivo, en lotes para no exceder
        # el largo máximo de URL que acepta el gateway de Supabase
        phones_existentes: set = set()
        ids_existentes: Dict[str, List[Any]] = {}               # teléfono → ids de los clientes que ya existían (para marcar a los que volvieron a cotizar)
        recotizaron: set = set()                                # teléfonos de clientes que ya existían y vienen de nuevo en el archivo
        info_existentes: Dict[str, List[Dict[str, Any]]] = {}   # teléfono → filas de los clientes que ya existían (dueño, estado, fechas)
        if phones_csv:
            phones_list = list(phones_csv)
            LOTE_TELEFONOS = 250
            for i in range(0, len(phones_list), LOTE_TELEFONOS):
                lote = phones_list[i:i + LOTE_TELEFONOS]
                phones_in = ",".join(lote)
                batch = await _supabase_request("GET", "/Cliente",
                    params={"Telefono": f"in.({phones_in})", "select": dup.COLUMNAS_CLIENTE},
                ) or []
                phones_existentes.update(r["Telefono"] for r in batch if r.get("Telefono"))
                for r in batch:
                    if r.get("Telefono") and r.get("id") is not None:
                        ids_existentes.setdefault(r["Telefono"], []).append(r["id"])
                        info_existentes.setdefault(r["Telefono"], []).append(r)

        # Resolver proyecto fijo (para SERVIU y para CSVs sin columna Proyecto)
        proyecto_fijo = None
        if proyecto_id:
            _proy_rows = await _supabase_request("GET", "/Proyecto",
                params={"id": f"eq.{proyecto_id}", "select": "id,nombre", "limit": "1"}) or []
            proyecto_fijo = _proy_rows[0] if _proy_rows else None
        proyecto_serviu = proyecto_fijo  # alias para bloque SERVIU

        creados, duplicados, errores, ids_creados = 0, [], [], []
        siguiente_usuario = asignador(usuario_id, reparto)
        es_admin = acceso is None                        # administración (owner y administradores): la única que puede reasignar
        veredictos: Dict[Any, Dict[str, Any]] = {}
        if es_admin and info_existentes:
            veredictos = await dup.evaluar([f for filas in info_existentes.values() for f in filas])
        reasignaciones: List[Dict[str, Any]] = []        # duplicados que se reasignarán
        ya_en_cola: set = set()
        por_proyecto: Dict[str, int] = {}
        asignados: Dict[str, int] = {}
        pendientes: List[Dict[str, Any]] = []            # clientes válidos esperando su paquete (se crean de a ``TAMANO_PAQUETE``)
        tel_pendientes: set = set()

        def encolar(payload, fila, nombre, telefono, nombre_proyecto, asignar_a):
            pendientes.append({"payload": payload, "fila": fila, "nombre": nombre, "telefono": telefono, "proyecto": nombre_proyecto, "asignar_a": asignar_a})
            tel_pendientes.add(telefono)
            phones_existentes.add(telefono)

        async def ya_cargados(paquete) -> Optional[Dict[Any, Any]]:
            """Qué clientes del paquete SÍ quedaron en la base (por si la respuesta se perdió pero el paquete entró): {(teléfono, proyecto): id}. None si no se pudo saber."""
            try:
                filas = await _supabase_request("GET", "/Cliente", params={
                    "Telefono": f"in.({','.join(p['telefono'] for p in paquete)})", "origen_carga": f"eq.{lote_carga}", "select": "id,Telefono,proyecto_id"}) or []
            except Exception:
                return None
            return {(f.get("Telefono"), str(f.get("proyecto_id"))): f.get("id") for f in filas}

        async def vaciar():
            """Crea los clientes pendientes. Primero todos juntos (rápido); si la base rechaza el paquete —lo deshace entero—, uno por uno: solo falla el que trae el problema."""
            nonlocal creados
            if not pendientes:
                return
            paquete = list(pendientes)
            pendientes.clear()
            tel_pendientes.clear()
            resultados: List[Any] = []                   # (creado?, id o error) de cada cliente, en el orden del archivo
            if simular:
                resultados = [(True, None)] * len(paquete)
            else:
                try:
                    r = await _supabase_request("POST", "/Cliente", json=[p["payload"] for p in paquete], extra_headers=_PREFER)
                    devueltas = r if isinstance(r, list) and len(r) == len(paquete) else [None] * len(paquete)
                    resultados = [(True, x.get("id") if isinstance(x, dict) else None) for x in devueltas]
                except Exception as ex_paquete:
                    logger.warning("Importación | un paquete de %s clientes falló (%s): se reintenta uno por uno", len(paquete), type(ex_paquete).__name__)
                    ya = await ya_cargados(paquete)
                    for p in paquete:
                        if ya is None:                    # no se pudo confirmar qué entró: no se reintenta (podría duplicar clientes)
                            resultados.append((False, ex_paquete))
                            continue
                        clave = (p["telefono"], str(p["payload"]["proyecto_id"]))
                        if clave in ya:
                            resultados.append((True, ya[clave]))
                            continue
                        try:
                            r1 = await _supabase_request("POST", "/Cliente", json=p["payload"], extra_headers=_PREFER)
                            resultados.append((True, r1[0].get("id") if isinstance(r1, list) and r1 and isinstance(r1[0], dict) else None))
                        except Exception as ex_fila:
                            resultados.append((False, ex_fila))
            for p, (ok, dato) in zip(paquete, resultados):
                if ok:
                    if dato is not None:
                        ids_creados.append({"id": dato, "nombre": p["nombre"], "telefono": p["telefono"]})
                    creados += 1
                    por_proyecto[p["proyecto"]] = por_proyecto.get(p["proyecto"], 0) + 1
                    asignados[str(p["asignar_a"] or "")] = asignados.get(str(p["asignar_a"] or ""), 0) + 1
                else:
                    phones_existentes.discard(p["telefono"])      # no quedó en la base: un teléfono repetido más abajo ya no sería «duplicado» de este
                    errores.append({"fila": p["fila"], "motivo": mensaje_publico(dato, "api_importar_clientes (fila)")})

        async def manejar_duplicado(fila, nombre, telefono, datos_raw, resolver_proyecto):
            """Un teléfono que ya existe (en la base o antes en este mismo archivo). Ver la regla en el docstring de la función."""
            recotizaron.add(telefono)
            entrada = {"fila": fila, "nombre": nombre, "telefono": telefono, "datos": datos_raw}
            filas_ex = info_existentes.get(telefono) or []
            if filas_ex and not es_admin:
                suyo = all(str(f.get("usuario_id")) == str(actor_id) for f in filas_ex)
                entrada.update({"resultado": "ya_tuyo" if suyo else "ya_asignado", "motivo": "Ya lo tienes asignado." if suyo else dup.MENSAJE_YA_ASIGNADO})
            elif filas_ex:
                reasignado, quedan = False, []
                for f in filas_ex:
                    v = veredictos.get(f["id"]) or {}
                    if f["id"] in ya_en_cola:
                        quedan.append("ya se reasignó en esta carga")
                    elif v.get("protegido"):
                        quedan.append("ya compró: se queda con su ejecutivo" if v.get("estado") == "compra" else
                                      f"está en «{ESTADOS_NO_REASIGNABLES.get(v.get('estado'), v.get('estado'))}»: se queda con su ejecutivo")
                    elif not v.get("reasignable"):
                        quedan.append("ya tiene ejecutivo y tuvo movimiento en los últimos 7 días" if v.get("dias_sin_cambios") is not None or v.get("ultimo_cambio") else
                                      ("no se pudo revisar su movimiento" if v.get("sin_datos") else "no se puede comprobar su último movimiento"))
                    elif not (reasignar or simular):
                        quedan.append("se queda con su ejecutivo (no se confirmó reasignar)")
                    else:
                        destino = siguiente_usuario()
                        if destino is None or str(destino) == str(f.get("usuario_id")):
                            quedan.append("la carga lo deja con el mismo ejecutivo" if destino else "la carga va sin asignar")
                            continue
                        try:
                            proyecto_destino = await resolver_proyecto()
                        except Exception:
                            proyecto_destino = None
                        ya_en_cola.add(f["id"])
                        reasignaciones.append({"id": f["id"], "nuevo_usuario": destino, "proyecto_id": proyecto_destino, "proyecto_anterior": f.get("proyecto_id"),
                                               "anterior_id": f.get("usuario_id"), "anterior": "", "motivo": dup.motivo_texto(v), "nombre": nombre, "telefono": telefono,
                                               "dias": v.get("dias_sin_cambios"), "estado": v.get("estado")})
                        reasignado = True
                entrada.update({"resultado": "reasignado" if reasignado else "se_queda",
                                "motivo": "Se reasigna: " + dup.motivo_texto(veredictos.get(filas_ex[0]["id"]) or {}) if reasignado else "; ".join(dict.fromkeys(quedan))})
            duplicados.append(entrada)

        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)

        n_filas = 0
        for i, row in enumerate(reader):
            fila = i + 2
            n_filas = i + 1
            try:
                if is_serviu:
                    nrow    = _norm_row_keys(row)
                    rut_num = (nrow.get("rut") or "").strip()
                    dv      = (nrow.get("dv") or "").strip()
                    if rut_num and dv:
                        rut = f"{rut_num}-{dv}"
                    elif rut_num:
                        rut = rut_num  # ya viene combinado, ej "17511100-K"
                    else:
                        rut = None
                    nombre  = " ".join(filter(None, [
                        (nrow.get("nombre") or "").strip(),
                        (nrow.get("primerapellido") or "").strip(),
                        (nrow.get("segundoapellido") or "").strip(),
                    ]))
                    tel_raw  = (nrow.get("movil") or nrow.get("fonodomicilio") or
                                nrow.get("fonotrabajo") or "").strip()
                    correo   = (nrow.get("email") or "").strip() or None
                    telefono = _normalize_phone(tel_raw)
                    if telefono in tel_pendientes:
                        await vaciar()                    # un teléfono repetido en el mismo archivo: antes de decidir si es duplicado, se crean los pendientes

                    datos_raw = {"Nombre": nombre, "Rut": rut or "",
                                 "Teléfono": tel_raw, "E-mail": correo or ""}

                    if not nombre or not telefono:
                        errores.append({"fila": fila, "motivo": "Nombre o Teléfono vacío", "datos": datos_raw})
                    elif not rut:
                        errores.append({"fila": fila, "nombre": nombre, "motivo": "Rut vacío", "datos": datos_raw})
                    elif not proyecto_serviu:
                        errores.append({"fila": fila, "nombre": nombre,
                                        "motivo": "Proyecto no encontrado", "datos": datos_raw})
                    elif telefono in phones_existentes:
                        async def _proyecto_serviu():
                            return proyecto_serviu["id"]
                        await manejar_duplicado(fila, nombre, telefono, datos_raw, _proyecto_serviu)
                    else:
                        asignar_a = siguiente_usuario()
                        encolar({
                            "proyecto_id": proyecto_serviu["id"],
                            "Contacto": nombre, "Rut": rut, "Correo": correo,
                            "Telefono": telefono, "estado_crm": None,
                            "Tramo de renta": None,
                            "tiene_subsidio": None,
                            "tipo_subsidio": None,
                            "tiene_propiedad": None,
                            "primer mensaje": True, "wtsp_habilitado": True,
                            "usuario_id": asignar_a,
                            "Fecha Ult. Gestión": datetime.now(timezone.utc).date().isoformat(),
                            "origen_carga": lote_carga,
                            "fuente": "excel",
                            "estado_gestion": "sin_contactar",
                        }, fila, nombre, telefono, proyecto_serviu.get("nombre") or "—", asignar_a)
                else:
                    nr              = _norm_row(row)
                    nombre_proyecto = nr.get("proyecto", "").strip()
                    nombre          = nr.get("contacto", "").strip()
                    rut             = nr.get("rut", "").strip()
                    correo          = nr.get("correo", "").strip() or None
                    tel_raw         = nr.get("telefono", "").strip()
                    telefono        = _normalize_phone(tel_raw)
                    if telefono in tel_pendientes:
                        await vaciar()
                    estado_crm      = nr.get("estado", "").strip() or None
                    tramo_renta     = nr.get("tramo_renta", "").strip() or None
                    sub_raw         = nr.get("tiene_subsidio", "").strip().lower()
                    tiene_subsidio  = True if sub_raw in ("si","sí","yes","1") else (False if sub_raw in ("no","0") else None)
                    tipo_subsidio   = nr.get("tipo_subsidio", "").strip() or None
                    prop_raw        = nr.get("tiene_propiedad", "").strip().lower()
                    tiene_propiedad = True if prop_raw in ("si","sí","yes","1") else (False if prop_raw in ("no","0") else None)

                    datos_raw = {"Contacto": nombre, "Rut": rut, "Correo": correo or "",
                                 "Teléfono": tel_raw, "Proyecto": nombre_proyecto,
                                 "Estado": estado_crm or "", "Tramo de renta": tramo_renta or "",
                                 "Tiene subsidio": sub_raw, "Tipo subsidio": tipo_subsidio or "",
                                 "Tiene propiedad": prop_raw}

                    # Si el CSV no trae Proyecto pero hay uno seleccionado, usarlo
                    proyecto_resuelto = proyecto_fijo if not nombre_proyecto and proyecto_fijo else None

                    if not nombre or not telefono:
                        errores.append({"fila": fila, "motivo": "Contacto o Teléfono vacío", "datos": datos_raw})
                    elif not rut:
                        errores.append({"fila": fila, "nombre": nombre, "motivo": "Rut vacío", "datos": datos_raw})
                    elif not nombre_proyecto and not proyecto_fijo:
                        errores.append({"fila": fila, "nombre": nombre, "motivo": "Proyecto vacío (agrega columna Proyecto o importa desde dentro de un proyecto)", "datos": datos_raw})
                    elif telefono in phones_existentes:
                        async def _proyecto_fila():
                            p = proyecto_resuelto or (await _buscar_id_proyecto(nombre_proyecto, todos_proyectos) if nombre_proyecto else None)
                            return p["id"] if p else None
                        await manejar_duplicado(fila, nombre, telefono, datos_raw, _proyecto_fila)
                    else:
                        if not proyecto_resuelto:
                            proyecto_resuelto = await _buscar_id_proyecto(nombre_proyecto, todos_proyectos)
                        if not proyecto_resuelto:
                            errores.append({"fila": fila, "nombre": nombre,
                                            "motivo": f"Proyecto '{nombre_proyecto}' no encontrado — agrega el alias en nombres_csv",
                                            "datos": datos_raw})
                        elif acceso is not None and not _puede_usar(acceso, proyecto_resuelto):
                            errores.append({"fila": fila, "nombre": nombre, "motivo": f"No tienes acceso al proyecto '{nombre_proyecto}'", "datos": datos_raw})
                        else:
                            asignar_a = siguiente_usuario()
                            encolar({
                                "proyecto_id": proyecto_resuelto["id"],
                                "Contacto": nombre, "Rut": rut, "Correo": correo,
                                "Telefono": telefono, "estado_crm": estado_crm,
                                "Tramo de renta": tramo_renta,
                                "tiene_subsidio": tiene_subsidio,
                                "tipo_subsidio": tipo_subsidio,
                                "tiene_propiedad": tiene_propiedad,
                                "primer mensaje": True, "wtsp_habilitado": True,
                                "usuario_id": asignar_a,
                                "Fecha Ult. Gestión": datetime.now(timezone.utc).date().isoformat(),
                                "origen_carga": lote_carga,
                                "fuente": "excel",
                                "estado_gestion": "sin_contactar",
                            }, fila, nombre, telefono, proyecto_resuelto.get("nombre") or "—", asignar_a)
            except Exception as ex:
                # mensaje de negocio tal cual; cualquier otro fallo → mensaje genérico con código (detalle en el log)
                errores.append({"fila": fila, "motivo": mensaje_publico(ex, "api_importar_clientes (fila)")})

            if len(pendientes) >= TAMANO_PAQUETE:
                await vaciar()
            yield f"data: {json.dumps({'t':'prog','n':i+1,'total':total,'creados':creados,'dups':len(duplicados),'errs':len(errores)})}\n\n"

        if pendientes:
            await vaciar()                               # el último paquete, aunque no esté completo
            yield f"data: {json.dumps({'t':'prog','n':n_filas,'total':total,'creados':creados,'dups':len(duplicados),'errs':len(errores)})}\n\n"
        errores.sort(key=lambda e: e["fila"])            # los de un paquete se anotan al cerrarlo: se dejan en el orden del archivo
        reasignadas: List[Dict[str, Any]] = reasignaciones
        fallidas_reasignar = 0
        if reasignaciones and not simular:
            nombres = await dup.nombres_de_usuarios(r["anterior_id"] for r in reasignaciones)
            for r in reasignaciones:
                r["anterior"] = nombres.get(str(r["anterior_id"]), "")
            resultado = await dup.aplicar(reasignaciones, lote_carga)
            reasignadas, fallidas_reasignar = resultado["hechas"], resultado["fallidas"]
        for r in reasignadas:
            asignados[str(r["nuevo_usuario"] or "")] = asignados.get(str(r["nuevo_usuario"] or ""), 0) + 1       # cuentan como «leads nuevos» de quien los recibe
        lista_reasignan: List[Dict[str, Any]] = []
        if simular and reasignaciones:                   # la revisión previa muestra TODA la lista: quién es, con qué ejecutivo está y hace cuántos días no tiene cambios
            nombres_lista = await dup.nombres_de_usuarios(r["anterior_id"] for r in reasignaciones)
            lista_reasignan = [{"nombre": r["nombre"], "telefono": r["telefono"], "ejecutivo": nombres_lista.get(str(r["anterior_id"]), "Sin ejecutivo"), "estado": r.get("estado"),
                                "dias": r.get("dias")} for r in reasignaciones[:LISTA_MAX]]
        if recotizaron and not simular:
            await marcar_recotizados([i for t in recotizaron for i in ids_existentes.get(t, [])], lote_carga)
        final = {'t': 'done', 'ok': True, 'creados': creados, 'duplicados': len(duplicados), 'errores': len(errores), 'detalle_errores': errores, 'detalle_duplicados': duplicados, 'ids_creados': ids_creados,
                 'reasignados': len(reasignadas), 'detalle_reasignados': [{"nombre": r["nombre"], "telefono": r["telefono"], "motivo": r["motivo"]} for r in reasignadas], 'fallidos_reasignar': fallidas_reasignar, 'lista_reasignan': lista_reasignan}
        if reparto:
            final['asignados'] = asignados                       # cuántos le tocaron a cada persona (clave vacía = sin asignar)
        if simular:
            final['por_proyecto'] = por_proyecto                 # a qué proyecto irían
        if actor_id is not None and not simular and asignados:                 # «tienes N leads nuevos que puedes contactar» a cada persona a la que le tocaron (menos a quien cargó, si se los asignó a sí misma)
            asyncio.create_task(avisar_leads_nuevos(dict(asignados), actor_id))
        yield f"data: {json.dumps(final)}\n\n"

    except Exception as e:
        yield f"data: {json.dumps({'t':'error','msg':mensaje_publico(e, 'api_importar_clientes')})}\n\n"
