"""Calculadora de ahorro y pie (``/calculadora``): los datos públicos que necesita el navegador. El cálculo en sí ocurre en la página, en el navegador de la
persona: lo que ella escribe (su ahorro) no viaja al servidor.

* **Subsidios:** las fichas de COMPRA publicadas, completas y al día (las que ya pasaron ``directorio.validar``), con su ahorro mínimo y su precio máximo en UF (cifras
  verificadas, nunca borradores) y la UF de hoy para los equivalentes en pesos.
* **Proyecto:** los datos de un proyecto público que la inmobiliaria carga en el CRM: ahorro/pie que pide, reserva, estacionamiento y, por cada tipología con stock, su
  precio, el subsidio que la inmobiliaria informa y su plan de pago del ahorro (de una vez o en cuotas, con la fecha de entrega). Del stock nunca el número.

Regla del dueño (2026-11-16, opción A): el pie del proyecto se paga SIEMPRE con ahorro + subsidio. Si el subsidio se suma, el ahorro que debe reunir la familia es el pie del proyecto MENOS el
subsidio, pero nunca menos que el ahorro mínimo del subsidio (en ese caso el pie queda sobre el que pide el proyecto). Sin subsidio que sumar (p. ej. una vivienda seminueva) el pie es solo el ahorro.
Si el ahorro mínimo del subsidio depende del caso (DS19) y el subsidio cubre todo el pie, la página no inventa una cifra: dice que depende. El monto del subsidio solo se suma si la inmobiliaria lo
informa para ESE subsidio (``TIPO_PROYECTO``: qué «tipo de subsidio» de la tipología corresponde a cada ficha). El cálculo está en la página (frontend/calculadora.html), no en el servidor.
"""
import logging
from typing import Any, Dict, List, Optional

from app.services import directorio as dr
from app.services import ficha_proyecto as fp
from app.services import seminuevos as sn
from app.services import uf as servicio_uf

logger = logging.getLogger("wtsp_pita")

# Qué «tipo de subsidio» de la tipología (Tipologia.tipo_subsidio) y qué aceptación del proyecto corresponden a cada ficha. Las demás fichas (DS49, DS1 Tramo 1 y 4) no tienen un monto que
# la inmobiliaria informe: se calcula el ahorro y no se suma ningún subsidio. «ambos» trae un solo monto que no se sabe de cuál de los dos es: nunca se suma.
TIPO_PROYECTO = {"ds1-tramo-2": "ds1_t23", "ds1-tramo-3": "ds1_t23", "ds19-integracion-social": "ds19"}
CLAVE_AHORRO, CLAVE_PRECIO_MAXIMO = "ahorro_minimo", "precio_maximo"


def _dato(f: Dict[str, Any], clave: str) -> Optional[Dict[str, Any]]:
    return next((d for d in f["datos"] if d["clave"] == clave), None)


async def subsidios() -> Dict[str, Any]:
    """Subsidios de compra con su ahorro mínimo y precio máximo, y la UF de hoy. Si el directorio no está disponible, lista vacía (la página lo dice)."""
    lista: List[Dict[str, Any]] = []
    try:
        fichas = await dr.fichas_publicas()
    except dr.DirectorioNoDisponible:
        logger.info("Calculadora | directorio no disponible: sin subsidios")
        fichas = {}
    for f in sorted(fichas.values(), key=lambda x: (x["orden"], x["nombre"], x["slug"])):
        if f["vencida"] or f["alcance"] != "completa" or f["grupo_clave"] != "comprar":
            continue
        ahorro, precio = _dato(f, CLAVE_AHORRO), _dato(f, CLAVE_PRECIO_MAXIMO)
        if not ahorro:
            continue
        lista.append({
            "slug": f["slug"], "ruta": f["ruta"], "nombre": f["nombre"], "revisado": f["revisado"],
            "ahorro_uf": ahorro["numero"], "ahorro_texto": ahorro["valor"], "llamado": ahorro["llamado"],
            "precio_maximo_uf": precio["numero"] if precio else None,
            "tipo_proyecto": TIPO_PROYECTO.get(f["slug"]),
        })
    uf = None
    try:
        hoy = await servicio_uf.uf_del_dia()
        if hoy:
            uf = {"valor": hoy[0], "fecha": hoy[1].isoformat()}
    except Exception:
        logger.exception("Calculadora | no se pudo leer la UF")
    return {"uf": uf, "subsidios": lista}


def _positivo(v: Any) -> Optional[float]:
    n = fp._a_numero(v)
    return n if n is not None and n > 0 else None


def _etapa(e: Dict[str, Any]) -> Dict[str, Any]:
    inmediata = e.get("estado") == "entrega_inmediata"
    cuotas = _positivo(e.get("num_cuotas"))
    fecha = str(e.get("fecha_entrega") or "").strip()[:10]
    return {
        "entrega": "inmediata" if inmediata else ("futura" if e.get("estado") == "entrega_futura" else None),
        "texto": fp._entrega(e),
        "fecha": fecha if len(fecha) == 10 and fecha[4] == "-" and fecha[7] == "-" else None,
        "modo": "unico" if inmediata else ("cuotas" if e.get("tipo_ahorro") == "cuotas" and cuotas else ("unico" if e.get("tipo_ahorro") == "unico" else None)),
        "cuotas": int(cuotas) if cuotas and not inmediata and e.get("tipo_ahorro") == "cuotas" else None,
    }


def armar_proyecto(p: Dict[str, Any], slug: str) -> Dict[str, Any]:
    semi = sn.es_semi(p)
    tipologias: List[Dict[str, Any]] = []
    for t in p.get("Tipologia") or []:
        if (t.get("estado") or "activo") != "activo":
            continue
        con_stock = [e for e in (t.get("EtapaTipologia") or []) if (fp._a_numero(e.get("stock")) or 0) > 0]
        if not con_stock:
            continue
        etapas: List[Dict[str, Any]] = []
        for e in con_stock:
            x = _etapa(e.get("Etapa") or {})
            if semi:                                     # la entrega depende de si está arrendada o vacía, y no se afirma cómo se paga el pie (va en la nota)
                x = {"entrega": "inmediata" if sn.condicion(p) == "vacant" else None, "texto": sn.texto_entrega(p), "fecha": None, "modo": None, "cuotas": None}
            if x not in etapas:
                etapas.append(x)
        monto = _positivo(t.get("monto_subsidio"))
        tipo = t.get("tipo_subsidio") if t.get("tipo_subsidio") in ("ds19", "ds1_t23", "ambos") else None
        tipologias.append({
            "nombre": str(t.get("nombre") or "Tipología"), "dormitorios": t.get("dormitorios"), "banos": t.get("banos"),
            "valor_uf": _positivo(t.get("valor_uf")),
            "subsidio": {"tipo": tipo, "monto_uf": monto} if monto and tipo else None,
            "etapas": etapas,
        })
    tipologias.sort(key=lambda t: (t["valor_uf"] is None, t["valor_uf"] or 0, t["nombre"]))
    return {
        "slug": slug, "nombre": str(p.get("nombre") or "Proyecto"), "ubicacion": str(p.get("ubicacion") or ""), "ruta": f"/viviendas/{slug}",
        "acepta_ds19": bool(p.get("acepta_ds19")), "acepta_ds1_t23": bool(p.get("acepta_ds1_t23")),
        "ahorro_pie_uf": _positivo(p.get("ahorro_minimo_uf")),
        "reserva_clp": _positivo(p.get("valor_reserva_clp")), "reserva_uf": _positivo(p.get("valor_reserva_uf")),
        "estacionamiento_uf": _positivo(p.get("valor_estacionamiento_uf")), "estacionamiento_obligatorio": bool(p.get("estacionamiento_obligatorio")),
        "pie_nota": sn.texto_pie(p, next((t["valor_uf"] for t in tipologias if t["valor_uf"]), None)) if semi else None,
        "tipologias": tipologias,
    }


async def proyecto(slug: str) -> Optional[Dict[str, Any]]:
    """Los datos de la calculadora de un proyecto público, o None si el slug no existe, el proyecto no está activo o está entre los ocultos del sitio."""
    if len(slug) > fp.SLUG_MAX or not fp.SLUG_VALIDO.match(slug):
        return None
    entrada = (await fp._indice_fichas()).get(slug)
    if not entrada:
        return None
    fila = await fp._fila(entrada["id"])
    if not fila or not fp.es_publico(fila):
        return None
    return armar_proyecto(fila, slug)
