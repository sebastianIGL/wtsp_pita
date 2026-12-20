"""Qué tipologías se le pueden ofrecer a un cliente (bot y plantillas de WhatsApp). Funciones puras.

Dos reglas (pedido del dueño, 2026-12-20: el bot ofrecía departamentos que no correspondían):
  · Solo se ofrece lo que se puede vender hoy: tipología «activa» y con stock. La que nunca se vinculó a una etapa se mantiene (no hay dato de stock que la descarte).
  · En un proyecto con DS19, las tipologías marcadas «solo DS1 Tramo 2 y 3» se reservan a quien YA tiene ese subsidio. En un proyecto sin DS19 son la oferta normal.
"""
from typing import Any, Dict, List, Optional, Tuple

SUBSIDIOS_DS1 = ("DS1_T2", "DS1_T3")          # como los registra el bot en el blob ``datos`` del prospecto
# Lo que hay que pedir a la base además de las columnas de la tipología
CAMPOS_DE_VENTA = "estado,EtapaTipologia(stock)"


def disponibles(tipologias: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Las activas y con stock, sin las columnas que solo sirven para decidirlo."""
    salida = []
    for t in tipologias or []:
        if (t.get("estado") or "activo") != "activo":
            continue
        vinculos = t.get("EtapaTipologia") or []
        if vinculos and not any((v.get("stock") or 0) > 0 for v in vinculos):
            continue
        salida.append({k: v for k, v in t.items() if k not in ("estado", "EtapaTipologia")})
    return salida


def para_cliente(tipologias: List[Dict[str, Any]], acepta_ds19: bool, subsidio_cliente: Optional[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """``(las que se le ofrecen, las reservadas a quien tiene DS1 T2/T3)``. Si solo quedan de DS1, se ofrecen esas (mostrando para qué subsidio son)."""
    if not acepta_ds19 or subsidio_cliente in SUBSIDIOS_DS1:
        return tipologias, []
    generales = [t for t in tipologias if t.get("tipo_subsidio") != "ds1_t23"]
    reservadas = [t for t in tipologias if t.get("tipo_subsidio") == "ds1_t23"]
    return (generales, reservadas) if generales else (tipologias, [])


def _numero(v: Any) -> Optional[float]:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and n > 0 else None


def referencia(tipologias: List[Dict[str, Any]], con_subsidio: bool) -> Tuple[Optional[float], Optional[float]]:
    """``(precio, monto de subsidio)`` de UNA misma tipología para las cifras de ejemplo: la más barata (entre las que tienen monto cargado, si el proyecto acepta subsidio).
    Nunca se mezcla el precio de una con el subsidio de otra."""
    con_precio = [t for t in tipologias if _numero(t.get("valor_uf"))]
    if not con_precio:
        return None, None
    con_monto = [t for t in con_precio if _numero(t.get("monto_subsidio"))] if con_subsidio else []
    t = min(con_monto or con_precio, key=lambda x: _numero(x.get("valor_uf")))
    return _numero(t.get("valor_uf")), (_numero(t.get("monto_subsidio")) if con_subsidio else None)
