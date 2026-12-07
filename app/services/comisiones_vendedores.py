"""Comisiones de los vendedores: lo ganado por cada uno (ventas en «Compra» que un administrador CONFIRMÓ) y la proyección si se concretan los que van en camino («Aprobado» y «En evaluación»).

* La comisión se define **por proyecto** (tabla ``ComisionVendedor``): un porcentaje del valor de la vivienda o un monto fijo en UF. Mientras un proyecto no la tenga, sus clientes salen
  «por confirmar» y no se suman: nunca se usa un porcentaje supuesto.
* El valor de la vivienda es el de lista de la tipología del cliente (sin tipología no hay precio, y un porcentaje no se puede calcular).
* La venta cuenta para quien tiene asignado el cliente HOY. El mes de una venta es el de la fecha en que se marcó «Compra» (hora de Chile).
* Una venta en «Compra» cuenta como ganada solo cuando owner o un administrador la confirma (tabla ``VentaConfirmada``); mientras tanto sale aparte, «sin confirmar». Al confirmar se puede anotar el
  precio final de venta (por ejemplo, con un descuento de oferta); sin él se usa el de lista. Si el cliente sale de «Compra» y vuelve a entrar, hay que confirmarla de nuevo.
* Es solo para owner y administradores (lo exige la ruta). La proyección se muestra aparte y nunca se suma a lo ganado.
"""
import re
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.clients.supabase import _supabase_request
from app.core.errors import AppError
from app.services.comisiones import _leer, _no_existe

ESTADOS = ("compra", "aprobado", "en_evaluacion")                         # estados de gestión que mira esta pantalla
ETAPAS = ("compra", "compra_sin_confirmar", "aprobado", "en_evaluacion")      # columnas de salida: «compra» = venta confirmada
TIPOS = ("pct", "uf")
MAX_UF = 100_000
MAX_PRECIO_UF = 1_000_000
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
    proyectos = await _leer("/Proyecto", {"select": "id,nombre", "order": "nombre.asc"})
    nombre_proyecto = {str(p["id"]): p.get("nombre") or "Proyecto sin nombre" for p in proyectos}
    ids_et = sorted({c["etapa_tipologia_id"] for c in clientes if c.get("etapa_tipologia_id") is not None})
    tipologias = {f["id"]: (f.get("Tipologia") or {}) for f in await _por_ids("/EtapaTipologia", ids_et, "id,Tipologia(nombre,valor_uf)")}
    usuarios = {str(u["id"]): u.get("nombre") or "Sin nombre" for u in await _leer("/Usuario", {"select": "id,nombre", "order": "id.asc"})}

    meses = sorted({m for c in clientes if c.get("estado_gestion") == "compra" and (m := mes_chile(c.get("estado_gestion_en")))}, reverse=True)
    vendedores: Dict[str, Dict[str, Any]] = {}
    por_proyecto: Dict[str, int] = {}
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
        comision = calcular(t and t.get("tipo"), _numero(t.get("valor")) if t else None, precio)
        caja = v["etapas"][etapa]
        caja["clientes"] += 1
        if comision is None:
            caja["por_confirmar"] += 1
        else:
            caja["comision_uf"] = round(caja["comision_uf"] + comision, 2)
        v["detalle"].append({"cliente_id": c["id"], "cliente": c.get("Contacto") or "Cliente", "proyecto": nombre_proyecto.get(pid, "Sin proyecto"), "tipologia": tip.get("nombre"), "etapa": etapa,
                             "precio_lista_uf": lista, "precio_uf": precio, "precio_final": bool(precio and lista and precio != lista), "comision_uf": comision,
                             "confirmada_por": (venta or {}).get("confirmada_por") if confirmada else None,
                             "vendida_en": fecha_chile(c.get("estado_gestion_en")) if c["estado_gestion"] == "compra" else None,
                             "regla": {"tipo": t.get("tipo"), "valor": _numero(t.get("valor"))} if t else None,
                             "motivo": None if comision is not None else ("falta la comisión del proyecto" if not t else "sin tipología (no hay precio)")})

    totales = _vacio()
    for v in vendedores.values():
        v["detalle"].sort(key=lambda d: (ETAPAS.index(d["etapa"]), d["proyecto"], d["cliente"]))
        for e in ETAPAS:
            for k in ("clientes", "comision_uf", "por_confirmar"):
                totales[e][k] = round(totales[e][k] + v["etapas"][e][k], 2)
    lista_proyectos = [{"proyecto_id": pid, "nombre": nombre, "clientes": por_proyecto.get(pid, 0), "tipo": (tasa.get(pid) or {}).get("tipo"), "valor": _numero((tasa.get(pid) or {}).get("valor")),
                        "actualizado_por": (tasa.get(pid) or {}).get("actualizado_por"), "actualizado_en": (tasa.get(pid) or {}).get("actualizado_en")} for pid, nombre in nombre_proyecto.items()]
    # primero los que tienen clientes y les falta la comisión; luego los demás con clientes; al final el resto, por nombre
    lista_proyectos.sort(key=lambda p: (0 if p["clientes"] and p["valor"] is None else 1 if p["clientes"] else 2, p["nombre"].lower()))
    return {"disponible": True, "confirmaciones": ventas is not None, "mes": mes or None, "meses": meses, "totales": totales,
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
            raise AppError("Ese cliente ya no está en «Compra»: actualiza la pantalla.", 409)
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
