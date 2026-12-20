"""Comisiones de los vendedores: lo ganado por cada uno (ventas en «Compra» que un administrador CONFIRMÓ) y la proyección si se concretan los que van en camino («Aprobado» y «En evaluación»).

* La comisión sale de la planilla «Estimador de Comisión Broker» (tablas ``PlanComision`` y ``PlanComisionAsignacion``): cada fila (plan) es un proyecto o grupo de proyectos con su ticket (UF), su % y el % que se lleva
  quien vende; la comisión por venta es **ticket × % × % broker** (en UF; fija por venta). Si un proyecto tiene dos filas (por ejemplo Alto Pirámide 1 y 2), se usa la de ticket más cercano al precio de la vivienda.
  Un proyecto puede además tener una comisión PROPIA (tabla ``ComisionVendedor``, un % del valor o UF fijas) que reemplaza a la del plan. Sin ninguna de las dos, la venta sale «por confirmar» y no se suma:
  nunca se usa un porcentaje supuesto.
* **Bono:** uno por cada 3 ventas completas del plan (monto ``bono_3_clp``), en pesos, aparte de la comisión.
* El valor de la vivienda es el de lista de la tipología del cliente (sin tipología no hay precio, y un porcentaje no se puede calcular).
* La venta cuenta para quien tiene asignado el cliente HOY. El mes de una venta es el de la fecha en que se marcó «Compra» (hora de Chile).
* Una venta en «Compra» cuenta como ganada solo cuando owner o un administrador la confirma (tabla ``VentaConfirmada``); mientras tanto sale aparte, «sin confirmar». Al confirmar se puede anotar el
  precio final de venta (por ejemplo, con un descuento de oferta); sin él se usa el de lista. Si el cliente sale de «Compra» y vuelve a entrar, hay que confirmarla de nuevo.
* Es solo para owner y administradores (lo exige la ruta). La proyección se muestra aparte y nunca se suma a lo ganado.
"""
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from app.clients.supabase import _supabase_request
from app.core.errors import AppError
from app.services.comisiones import _leer, _no_existe, planes_de_proyecto

ESTADOS = ("compra", "aprobado", "en_evaluacion")                         # estados de gestión que mira esta pantalla
ETAPAS = ("compra", "compra_sin_confirmar", "aprobado", "en_evaluacion")      # columnas de salida: «compra» = venta confirmada
TIPOS = ("pct", "uf")
MAX_UF = 100_000
MAX_PRECIO_UF = 1_000_000
BONO_CADA = 3                      # un bono por cada 3 ventas completas de un plan
_CHILE = ZoneInfo("America/Santiago")
_MES = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_LOTE = 100


def _numero(v: Any) -> Optional[float]:
    if isinstance(v, bool):
        return None
    try:
        n = float(str(v).strip().replace(",", ".")) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and abs(n) != float("inf") else None


def calcular(tipo: Optional[str], valor: Optional[float], precio_uf: Optional[float]) -> Optional[float]:
    """La comisión en UF, o ``None`` si todavía no se puede calcular (sin comisión definida, o porcentaje sin precio)."""
    if valor is None:
        return None
    if tipo == "uf":
        return round(valor, 2)
    if tipo == "pct" and precio_uf:
        return round(precio_uf * valor / 100.0, 2)
    return None


def _fecha(v: Any) -> Optional[datetime]:
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_CHILE)


def confirmacion_vigente(venta: Optional[Dict[str, Any]], compra_desde: Any) -> bool:
    """¿La confirmación sigue valiendo? Sí si se hizo después de que el cliente pasó a «Compra» (si salió y volvió a entrar, hay que confirmar de nuevo)."""
    if not venta:
        return False
    hecha, desde = _fecha(venta.get("confirmada_en")), _fecha(compra_desde)
    return bool(hecha) and (desde is None or hecha >= desde)


def fecha_chile(iso: Any) -> Optional[str]:
    """``AAAA-MM-DD`` en hora de Chile (el día en que se marcó «Compra»)."""
    t = _fecha(iso)
    return t.astimezone(_CHILE).strftime("%Y-%m-%d") if t else None


def mes_chile(iso: Any) -> Optional[str]:
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t.astimezone(_CHILE).strftime("%Y-%m") if t.tzinfo else t.strftime("%Y-%m")


async def _por_ids(ruta: str, ids: List[Any], select: str) -> List[Dict[str, Any]]:
    filas: List[Dict[str, Any]] = []
    for i in range(0, len(ids), _LOTE):
        filas += await _supabase_request("GET", ruta, params={"id": f"in.({','.join(str(x) for x in ids[i:i + _LOTE])})", "select": select}) or []
    return filas


async def _confirmaciones() -> Optional[Dict[int, Dict[str, Any]]]:
    """Las ventas confirmadas por cliente, o ``None`` si la tabla aún no existe (entonces todas las compras cuentan como antes, y la pantalla lo avisa)."""
    try:
        filas = await _leer("/VentaConfirmada", {"select": "cliente_id,confirmada_en,confirmada_por,precio_uf", "order": "cliente_id.asc"})
    except Exception as e:
        if _no_existe(e):
            return None
        raise
    return {int(f["cliente_id"]): f for f in filas}


async def cargar_planes() -> Tuple[Dict[str, Dict[str, Any]], List[Dict[str, Any]]]:
    """Los planes activos de la planilla (por clave, en su orden) y a qué proyectos se asignan. Sin las tablas o sin planes: ``({}, [])`` (todo sigue como antes, con la comisión propia de cada proyecto)."""
    try:
        planes = await _leer("/PlanComision", {"select": "*", "order": "orden.asc,clave.asc"})
        asignaciones = await _leer("/PlanComisionAsignacion", {"select": "plan_clave,proyecto_id,inmobiliaria_id", "order": "id.asc"})
    except Exception as e:
        if _no_existe(e):
            return {}, []
        raise
    return {p["clave"]: p for p in planes if p.get("activo") is not False}, asignaciones


def comision_plan_uf(plan: Dict[str, Any]) -> Optional[float]:
    """La comisión por venta en UF según la planilla: ticket × % × % broker (o ticket × el % efectivo, si el plan aún no trae las dos columnas)."""
    ticket, nuestro, broker, efectivo = (_numero(plan.get(k)) for k in ("ticket_uf", "porcentaje_comision", "porcentaje_broker", "porcentaje"))
    if ticket is None:
        return None
    if nuestro is not None and broker is not None:
        return round(ticket * nuestro / 100.0 * broker / 100.0, 6)
    return None if efectivo is None else round(ticket * efectivo / 100.0, 6)


ENTREGA_DE_ESTADO = {"entrega_inmediata": "inmediata", "entrega_futura": "futura"}


def elegir_plan(candidatos: List[Dict[str, Any]], precio_uf: Optional[float], entrega: Optional[str] = None) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """El plan de una venta entre los del proyecto. Primero por ENTREGA, si las filas la traen (Vértice I es entrega inmediata y Vértice II, futura): se descartan las de la otra entrega;
    si no se sabe la entrega de la venta (sin tipología) y las filas se distinguen por ella, no se adivina. Después: la única, o la de ticket más cercano al precio (sin precio, o con un empate, no se puede elegir)."""
    if not candidatos:
        return None, None
    if entrega:
        candidatos = [p for p in candidatos if not p.get("entrega") or p["entrega"] == entrega] or candidatos
    elif len({p["entrega"] for p in candidatos if p.get("entrega")}) > 1:
        return None, "sin tipología (no se sabe si es entrega inmediata o futura)"
    if len(candidatos) == 1:
        return candidatos[0], None
    if not precio_uf:
        return None, "sin tipología (no hay precio)"
    cercania = sorted(candidatos, key=lambda p: (abs((_numero(p.get("ticket_uf")) or 0) - precio_uf), p.get("orden") or 0))
    if abs((_numero(cercania[0].get("ticket_uf")) or 0) - precio_uf) == abs((_numero(cercania[1].get("ticket_uf")) or 0) - precio_uf):
        return None, "hay dos filas de la planilla con el mismo ticket (falta indicar la entrega)"            # un empate no se adivina
    return cercania[0], None


def _vacio() -> Dict[str, Any]:
    return {e: {"clientes": 0, "comision_uf": 0.0, "por_confirmar": 0} for e in ETAPAS}


async def resumen(mes: Optional[str] = None) -> Dict[str, Any]:
    """Todo lo que muestra la pantalla. ``mes`` (``AAAA-MM``) limita lo GANADO a las ventas de ese mes; la proyección es siempre la de hoy. Sin la tabla: ``{"disponible": False}``."""
    if mes and not _MES.match(mes):
        raise AppError("El mes no es válido.", 400)
    try:
        tasas = await _leer("/ComisionVendedor", {"select": "proyecto_id,tipo,valor,actualizado_en,actualizado_por", "order": "proyecto_id.asc"})
    except Exception as e:
        if _no_existe(e):
            return {"disponible": False}
        raise
    tasa = {str(t["proyecto_id"]): t for t in tasas}
    ventas = await _confirmaciones()
    clientes = await _leer("/Cliente", {"estado_gestion": f"in.({','.join(ESTADOS)})", "archivado": "not.is.true",
                                        "select": "id,Contacto,usuario_id,proyecto_id,etapa_tipologia_id,estado_gestion,estado_gestion_en", "order": "id.asc"})
    proyectos = await _leer("/Proyecto", {"select": "id,nombre,inmobiliaria_id", "order": "nombre.asc"})
    nombre_proyecto = {str(p["id"]): p.get("nombre") or "Proyecto sin nombre" for p in proyectos}
    inmobiliaria = {str(p["id"]): p.get("inmobiliaria_id") for p in proyectos}
    planes, asignaciones = await cargar_planes()
    estados: Dict[str, List[str]] = {}
    entrega_de_etapa: Dict[Any, Optional[str]] = {}
    if planes:
        for e in await _leer("/Etapa", {"select": "id,proyecto_id,estado", "order": "id.asc"}):
            estados.setdefault(str(e.get("proyecto_id")), []).append(str(e.get("estado") or ""))
            entrega_de_etapa[e.get("id")] = ENTREGA_DE_ESTADO.get(str(e.get("estado") or ""))

    def candidatos(pid: str) -> List[Dict[str, Any]]:
        return [planes[k] for k in planes_de_proyecto({"id": pid, "inmobiliaria_id": inmobiliaria.get(pid)}, asignaciones, estados.get(pid, [])) if k in planes] if planes else []
    ids_et = sorted({c["etapa_tipologia_id"] for c in clientes if c.get("etapa_tipologia_id") is not None})
    filas_et = await _por_ids("/EtapaTipologia", ids_et, "id,etapa_id,Tipologia(nombre,valor_uf)")
    tipologias = {f["id"]: (f.get("Tipologia") or {}) for f in filas_et}
    etapa_de_tipologia = {f["id"]: f.get("etapa_id") for f in filas_et}
    usuarios = {str(u["id"]): u.get("nombre") or "Sin nombre" for u in await _leer("/Usuario", {"select": "id,nombre", "order": "id.asc"})}

    meses = sorted({m for c in clientes if c.get("estado_gestion") == "compra" and (m := mes_chile(c.get("estado_gestion_en")))}, reverse=True)
    vendedores: Dict[str, Dict[str, Any]] = {}
    por_proyecto: Dict[str, int] = {}
    ventas_del_plan: Dict[Tuple[str, str], int] = {}                   # (vendedor, plan) → ventas confirmadas: de ahí salen los bonos
    for c in clientes:
        etapa, pid = c["estado_gestion"], str(c.get("proyecto_id") or "")
        if pid:
            por_proyecto[pid] = por_proyecto.get(pid, 0) + 1
        if etapa == "compra" and mes and mes_chile(c.get("estado_gestion_en")) != mes:         # el mes de una venta es el de cuando se marcó «Compra»
            continue
        uid = str(c.get("usuario_id") or "")
        v = vendedores.setdefault(uid, {"usuario_id": uid or None, "nombre": usuarios.get(uid, "Sin asignar" if not uid else "Otra persona"), "etapas": _vacio(), "detalle": []})
        tip = tipologias.get(c.get("etapa_tipologia_id")) or {}
        lista = _numero(tip.get("valor_uf"))
        lista = lista if lista and lista > 0 else None
        precio, confirmada, venta = lista, None, None
        if etapa == "compra":
            venta = (ventas or {}).get(c["id"])
            confirmada = True if ventas is None else confirmacion_vigente(venta, c.get("estado_gestion_en"))
            etapa = "compra" if confirmada else "compra_sin_confirmar"
            if confirmada and venta and _numero(venta.get("precio_uf")):
                precio = _numero(venta["precio_uf"])                    # el precio final que anotó quien confirmó
        t = tasa.get(pid)
        plan, motivo_plan = elegir_plan(candidatos(pid), precio, entrega_de_etapa.get(etapa_de_tipologia.get(c.get("etapa_tipologia_id"))))
        if t:                                                           # la comisión propia del proyecto reemplaza a la del plan
            comision, motivo = calcular(t.get("tipo"), _numero(t.get("valor")), precio), "sin tipología (no hay precio)"
        elif plan:
            comision, motivo = comision_plan_uf(plan), "falta la comisión del plan"
        else:
            comision, motivo = None, motivo_plan or "falta la comisión del proyecto"
        if plan and etapa == "compra":
            ventas_del_plan[(uid, plan["clave"])] = ventas_del_plan.get((uid, plan["clave"]), 0) + 1
        caja = v["etapas"][etapa]
        caja["clientes"] += 1
        if comision is None:
            caja["por_confirmar"] += 1
        else:
            caja["comision_uf"] = round(caja["comision_uf"] + comision, 4)
        v["detalle"].append({"cliente_id": c["id"], "cliente": c.get("Contacto") or "Cliente", "proyecto": nombre_proyecto.get(pid, "Sin proyecto"), "tipologia": tip.get("nombre"), "etapa": etapa,
                             "precio_lista_uf": lista, "precio_uf": precio, "precio_final": bool(precio and lista and precio != lista), "comision_uf": comision,
                             "confirmada_por": (venta or {}).get("confirmada_por") if confirmada else None,
                             "vendida_en": fecha_chile(c.get("estado_gestion_en")) if c["estado_gestion"] == "compra" else None,
                             "regla": {"tipo": t.get("tipo"), "valor": _numero(t.get("valor"))} if t else None,
                             "proyecto_id": pid or None, "plan": plan["nombre"] if plan else None, "plan_clave": plan["clave"] if plan else None, "origen": "propia" if t else ("plan" if plan else None),
                             "motivo": None if comision is not None else motivo})

    totales = _vacio()
    totales["bonos_clp"] = 0
    for v in vendedores.values():
        v["detalle"].sort(key=lambda d: (ETAPAS.index(d["etapa"]), d["proyecto"], d["cliente"]))
        v["bonos"] = []
        for (uid_, clave), n in sorted(ventas_del_plan.items(), key=lambda kv: (planes[kv[0][1]].get("orden") or 0, kv[0][1])):
            bono = _numero(planes[clave].get("bono_3_clp")) or 0
            if uid_ == (v["usuario_id"] or "") and bono > 0:
                v["bonos"].append({"plan": planes[clave]["nombre"], "plan_clave": clave, "ventas": n, "cada": BONO_CADA, "cantidad": n // BONO_CADA, "bono_clp": bono, "total_clp": (n // BONO_CADA) * bono})
        v["bonos_clp"] = sum(b["total_clp"] for b in v["bonos"])
        totales["bonos_clp"] += v["bonos_clp"]
        for e in ETAPAS:
            for k in ("clientes", "comision_uf", "por_confirmar"):
                totales[e][k] = round(totales[e][k] + v["etapas"][e][k], 4)
    lista_proyectos = []
    for pid, nombre in nombre_proyecto.items():
        propia, planes_p = tasa.get(pid) or {}, candidatos(pid)
        lista_proyectos.append({"proyecto_id": pid, "nombre": nombre, "clientes": por_proyecto.get(pid, 0), "tipo": propia.get("tipo"), "valor": _numero(propia.get("valor")),
                                "actualizado_por": propia.get("actualizado_por"), "actualizado_en": propia.get("actualizado_en"),
                                "plan": " / ".join(p_["nombre"] for p_ in planes_p) or None, "origen": "propia" if propia else ("plan" if planes_p else None)})
    # primero los que tienen clientes y les falta la comisión (ni propia ni plan); luego los demás con clientes; al final el resto, por nombre
    lista_proyectos.sort(key=lambda p: (0 if p["clientes"] and p["origen"] is None else 1 if p["clientes"] else 2, p["nombre"].lower()))
    return {"disponible": True, "confirmaciones": ventas is not None, "planes": bool(planes), "mes": mes or None, "meses": meses, "totales": totales,
            "vendedores": sorted(vendedores.values(), key=lambda v: (-v["etapas"]["compra"]["comision_uf"], -v["etapas"]["compra"]["clientes"], v["nombre"].lower())),
            "proyectos": lista_proyectos}


async def confirmar_venta(cliente_id: int, cuerpo: Any, quien: Optional[str]) -> Dict[str, Any]:
    """Confirma la venta de un cliente que está en «Compra» (con su precio final opcional, en UF) o quita la confirmación (``{"confirmar": false}``)."""
    if not isinstance(cuerpo, dict):
        raise AppError("Faltan los datos de la venta.", 400)
    filas = await _supabase_request("GET", "/Cliente", params={"id": f"eq.{int(cliente_id)}", "select": "id,estado_gestion", "limit": "1"}) or []
    if not filas:
        raise AppError("Ese cliente no existe.", 404)
    try:
        if cuerpo.get("confirmar") is False:
            await _supabase_request("DELETE", "/VentaConfirmada", params={"cliente_id": f"eq.{int(cliente_id)}"})
            return {"ok": True, "confirmada": False}
        if filas[0].get("estado_gestion") != "compra":
            raise AppError("Ese cliente ya no está en «Cierre ganado»: actualiza la pantalla.", 409)
        crudo, precio = cuerpo.get("precio_uf"), None
        if crudo is not None and str(crudo).strip() != "":
            precio = _numero(crudo)
            if precio is None or not 0 < precio <= MAX_PRECIO_UF:
                raise AppError("El precio final debe ser un número de UF mayor que cero.", 400)
        await _supabase_request("POST", "/VentaConfirmada", params={"on_conflict": "cliente_id"},
                                json={"cliente_id": int(cliente_id), "confirmada_en": datetime.now(_CHILE).isoformat(), "confirmada_por": (quien or "")[:120] or None, "precio_uf": precio},
                                extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"})
    except AppError:
        raise
    except Exception as e:
        if _no_existe(e):
            raise AppError("La confirmación de ventas todavía no está configurada en la base de datos.", 503)
        raise
    return {"ok": True, "confirmada": True, "precio_uf": precio}


def leer_comision(cuerpo: Any) -> Optional[Dict[str, Any]]:
    """``{tipo, valor}`` ya validado, o ``None`` si se quiere dejar «por confirmar» (valor vacío)."""
    if not isinstance(cuerpo, dict):
        raise AppError("Faltan los datos de la comisión.", 400)
    crudo = cuerpo.get("valor")
    if crudo is None or str(crudo).strip() == "":
        return None
    tipo, valor = cuerpo.get("tipo"), _numero(crudo)
    if tipo not in TIPOS:
        raise AppError("Elige si la comisión es un porcentaje o un monto en UF.", 400)
    if valor is None or valor <= 0 or valor > MAX_UF:
        raise AppError("La comisión debe ser un número mayor que cero.", 400)
    if tipo == "pct" and valor > 100:
        raise AppError("El porcentaje no puede ser mayor que 100.", 400)
    return {"tipo": tipo, "valor": valor}


async def guardar(proyecto_id: str, cuerpo: Any, quien: Optional[str]) -> Dict[str, Any]:
    """Guarda (o quita) la comisión de un proyecto. Deja quién la puso y cuándo."""
    try:
        pid = str(uuid.UUID(str(proyecto_id)))
    except ValueError:
        raise AppError("Ese proyecto no existe.", 404)
    comision = leer_comision(cuerpo)
    if not await _supabase_request("GET", "/Proyecto", params={"id": f"eq.{pid}", "select": "id", "limit": "1"}):
        raise AppError("Ese proyecto no existe.", 404)
    try:
        if comision is None:
            await _supabase_request("DELETE", "/ComisionVendedor", params={"proyecto_id": f"eq.{pid}"})
        else:
            await _supabase_request("POST", "/ComisionVendedor", params={"on_conflict": "proyecto_id"},
                                    json={"proyecto_id": pid, **comision, "actualizado_por": (quien or "")[:120] or None, "actualizado_en": datetime.now(_CHILE).isoformat()},
                                    extra_headers={"Prefer": "resolution=merge-duplicates,return=minimal"})
    except Exception as e:
        if _no_existe(e):
            raise AppError("Las comisiones por proyecto todavía no están configuradas en la base de datos.", 503)
        raise
    return {"ok": True, "comision": comision}
