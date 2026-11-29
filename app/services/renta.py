"""Arriendo y rentabilidad bruta de las viviendas semi-nuevas **arrendadas**. Una sola fuente para cotización, evaluación, CRM y bot.

La sincronización con Buydepa guarda en ``Proyecto.datos_internos["renta"]`` el bloque ``investment`` del detalle del departamento. De ahí solo sale hacia fuera lo que arma este módulo:
el arriendo mensual y la rentabilidad bruta calculada aquí (arriendo × 12 ÷ precio en UF × UF del día). La ``capRate`` de Buydepa se guarda pero **no se muestra** (llega en cero o con
valores imposibles) y la ficha pública no muestra nada de esto. Decisiones del dueño (2026-11-28): un arriendo bajo $10.000 es un relleno y cuenta como «sin dato».
"""
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, Optional

from app.clients.supabase import _supabase_request
from app.services import seminuevos as sn
from app.services import uf as servicio_uf

logger = logging.getLogger("wtsp_pita")

ETIQUETA = "Arriendo mensual y rentabilidad bruta referencial, según información de Buydepa; no incluye gastos comunes ni contribuciones"
ARRIENDO_MINIMO_CLP = 10_000
VIGENCIA = timedelta(days=7)


def _numero(v: Any) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v < 0 or v == float("inf"):
        return None
    return v


def desde_investment(investment: Dict[str, Any], ahora: datetime) -> Dict[str, Any]:
    """Lo que se guarda en ``datos_internos["renta"]``."""
    arriendo = _numero(investment.get("rentPrice"))
    return {
        "rentPrice": int(round(arriendo)) if arriendo is not None and arriendo >= ARRIENDO_MINIMO_CLP else None,
        "capRate": _numero(investment.get("capRate")),
        "commonExpenses": _numero(investment.get("commonExpenses")),
        "contributions": _numero(investment.get("contributions")),
        "consultado_en": ahora.isoformat(),
    }


def _guardada(p: Any) -> Dict[str, Any]:
    internos = (p or {}).get("datos_internos")
    r = internos.get("renta") if isinstance(internos, dict) else None
    return r if isinstance(r, dict) else {}


def vencida(p: Any, ahora: datetime) -> bool:
    """True si nunca se consultó o la consulta tiene más de 7 días."""
    try:
        d = datetime.fromisoformat(str(_guardada(p).get("consultado_en")).replace("Z", "+00:00"))
    except ValueError:
        return True
    return ahora - (d if d.tzinfo else d.replace(tzinfo=timezone.utc)) > VIGENCIA


def arriendo_clp(p: Any) -> Optional[int]:
    """El arriendo mensual, solo si la vivienda es semi-nueva, está arrendada y hay un monto creíble."""
    if not (sn.es_semi(p) and sn.arrendado(p)):
        return None
    v = _numero(_guardada(p).get("rentPrice"))
    return int(v) if v is not None and v >= ARRIENDO_MINIMO_CLP else None


def rentabilidad_bruta(arriendo: Any, precio_uf: Any, valor_uf: Any) -> Optional[float]:
    """Rentabilidad bruta anual en %, con un decimal. ``None`` si falta el precio o la UF del día (nunca se inventa)."""
    a, precio, uf = _numero(arriendo), _numero(precio_uf), _numero(valor_uf)
    if not a or not precio or not uf:
        return None
    return round(a * 12 * 100 / (precio * uf), 1)


def armar(p: Any, precio_uf: Any, valor_uf: Any) -> Optional[Dict[str, Any]]:
    """Lo que se puede mostrar, ya escrito. ``None`` si no hay arriendo que mostrar."""
    arriendo = arriendo_clp(p)
    if arriendo is None:
        return None
    pct = rentabilidad_bruta(arriendo, precio_uf, valor_uf)
    return {
        "arriendo_clp": arriendo,
        "arriendo": "$" + f"{arriendo:,}".replace(",", "."),
        "rentabilidad_pct": pct,
        "rentabilidad": None if pct is None else f"{pct:.1f}".replace(".", ",") + " %",
        "nota": ETIQUETA,
    }


def texto(info: Dict[str, Any]) -> str:
    rentabilidad = f" Rentabilidad bruta anual: {info['rentabilidad']}." if info.get("rentabilidad") else ""
    return f"Arriendo mensual: {info['arriendo']}.{rentabilidad} {info['nota']}."


async def _valor_uf() -> Optional[float]:
    dato = await servicio_uf.uf_del_dia()
    return dato[0] if dato else None


async def del_proyecto(proyecto_id: Any, p: Any, precio_uf: Any) -> Optional[Dict[str, Any]]:
    """La renta de ese proyecto para mostrar. ``p`` es la fila que ya tiene quien llama (basta con ``condicion_propiedad`` y ``datos_externos``): solo si está arrendada se lee la base.
    Es un extra: si algo falla se devuelve ``None`` y la cotización, el correo o el bot siguen sin él."""
    if not proyecto_id or not (sn.es_semi(p) and sn.arrendado(p)):
        return None
    try:
        filas = await _supabase_request("GET", "/Proyecto", params={"id": f"eq.{proyecto_id}", "select": "condicion_propiedad,datos_externos,datos_internos", "limit": "1"}) or []
        if not filas or arriendo_clp(filas[0]) is None:
            return None
        return armar(filas[0], precio_uf, await _valor_uf())
    except Exception as e:
        logger.warning("Renta | no se pudo leer la renta de un proyecto (%s)", type(e).__name__)      # el detalle podría traer datos internos
        return None


async def de_la_lista(ids: Iterable[Any]) -> Dict[Any, Dict[str, Any]]:
    """``{proyecto_id: renta}`` de los arrendados entre esos proyectos (vista del ejecutivo en el CRM). Si algo falla, vacío."""
    pedidos = set(ids)
    if not pedidos:
        return {}
    try:
        filas = await _supabase_request("GET", "/Proyecto", params={"condicion_propiedad": "eq.semi-nueva", "select": "id,condicion_propiedad,datos_externos,datos_internos,Tipologia(valor_uf)"}) or []
        con_arriendo = [p for p in filas if p.get("id") in pedidos and arriendo_clp(p) is not None]
        if not con_arriendo:
            return {}
        uf = await _valor_uf()
        return {p["id"]: armar(p, next((t.get("valor_uf") for t in p.get("Tipologia") or [] if t.get("valor_uf")), None), uf) for p in con_arriendo}
    except Exception as e:
        logger.warning("Renta | no se pudo armar la renta de la lista de proyectos (%s)", type(e).__name__)
        return {}
