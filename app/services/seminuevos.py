"""Lo que se dice de una vivienda semi-nueva: comuna, entrega según esté arrendada o vacía, y el esquema del pie que informa Buydepa. Una sola fuente para ficha, calculadora, cotización,
evaluación y bot (así nunca se contradicen).

La sincronización con Buydepa deja en ``Proyecto.datos_externos`` (puede mostrarse) y en ``Proyecto.datos_internos`` (**nunca** sale a una ruta pública, a la pantalla ni a un log).

Confirmado por el dueño (negocio, no por la documentación de la API):
  * ``condition = rented``: hay un inquilino pagando una mensualidad; se vende como inversión. NUNCA se dice «Entrega inmediata».
  * ``condition = vacant``: no hay inquilino.
  * ``condition`` vacío: no se asume nada.
Las funciones son puras (no leen ni escriben la base).
"""
import re
from typing import Any, Dict, List, Optional, Tuple

ENTREGA_VACIA = "Entrega inmediata"
ENTREGA_ARRENDADA = "Arrendado · con renta actual"
ENTREGA_SIN_DATO = "Entrega a coordinar"
NOTA_BUYDEPA = "según información de Buydepa, sujeto a confirmación"

CLAVES_EXTERNAS = ("comuna", "condition", "studio", "latitude", "longitude", "maxInstallments", "cashDownpaymentPercentage", "buydepaFinancingPercentage", "parkings", "storages")
CLAVES_INTERNAS = ("slug", "realEstateAgency", "isExternal", "tags", "relativeDiscountPercentage", "hasInmersiveView")

_COMUNA = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ' .-]{2,40}$")


def es_semi(p: Any) -> bool:
    return bool(p) and (p.get("condicion_propiedad") or "nueva") == "semi-nueva"


def externos(p: Any) -> Dict[str, Any]:
    d = (p or {}).get("datos_externos")
    return d if isinstance(d, dict) else {}


def condicion(p: Any) -> Optional[str]:
    """``"vacant"``, ``"rented"`` o ``None`` (sin dato: no se asume nada)."""
    c = externos(p).get("condition")
    return c if c in ("vacant", "rented") else None


def arrendado(p: Any) -> bool:
    return condicion(p) == "rented"


def texto_entrega(p: Any) -> str:
    c = condicion(p)
    return ENTREGA_VACIA if c == "vacant" else ENTREGA_ARRENDADA if c == "rented" else ENTREGA_SIN_DATO


def etiqueta_evaluacion(p: Any) -> Tuple[str, str]:
    """``(campo «Entrega» del correo y la vista previa, final del asunto)`` de una semi-nueva."""
    c = condicion(p)
    if c == "vacant":
        return "Inmediata", "Entrega Inmediata"
    if c == "rented":
        return "Arrendado, con renta actual", "Arrendado"
    return "A coordinar", "Entrega a coordinar"


def comuna(p: Any) -> Optional[str]:
    c = externos(p).get("comuna")
    return c if isinstance(c, str) and c.strip() else None


def comuna_de_direccion(direccion: Any) -> Optional[str]:
    """El último tramo de «Calle, número, Comuna». ``None`` si no hay comas o no parece un nombre de comuna."""
    partes = [x.strip() for x in str(direccion or "").split(",")]
    if len(partes) < 2:
        return None
    ultima = " ".join(partes[-1].split())
    return ultima if _COMUNA.match(ultima) else None


def _numero(v: Any, minimo: float, maximo: float) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not minimo <= v <= maximo:
        return None
    return v


def _cantidad(v: Any) -> Optional[int]:
    n = _numero(v, 0, 20)
    return int(n) if n is not None and n == int(n) else None


def estacionamientos_y_bodegas(p: Any) -> List[str]:
    """«1 estacionamiento», «2 bodegas»… Solo lo que hay: un cero o un dato que no viene no se menciona."""
    salida = []
    for clave, uno, varios in (("parkings", "estacionamiento", "estacionamientos"), ("storages", "bodega", "bodegas")):
        n = _cantidad(externos(p).get(clave))
        if n:
            salida.append(f"{n} {uno if n == 1 else varios}")
    return salida


_LLAVE_MAPA = re.compile(r"^[A-Za-z0-9_-]{20,80}$")


def llave_de_mapa(valor: Any) -> Optional[str]:
    """La llave de Google para el mapa, o ``None`` si no está o no tiene forma de llave (entonces se usa OpenStreetMap)."""
    v = str(valor or "").strip()
    return v if _LLAVE_MAPA.match(v) else None


def mapa(p: Any, llave: Any = None) -> Optional[Dict[str, str]]:
    """El mapa de la ficha y el enlace para abrirlo aparte: el de Google (API oficial para incrustar) si hay llave; si no, OpenStreetMap. ``None`` sin coordenadas o si caen fuera de Chile continental."""
    lat, lon = _numero(externos(p).get("latitude"), -56.0, -17.0), _numero(externos(p).get("longitude"), -76.0, -66.0)
    if lat is None or lon is None:
        return None
    enlace = f"https://www.google.com/maps/search/?api=1&query={lat:.6f}%2C{lon:.6f}"
    google = llave_de_mapa(llave)
    if google:
        return {"marco": f"https://www.google.com/maps/embed/v1/place?key={google}&q={lat:.6f}%2C{lon:.6f}&zoom=16&language=es", "enlace": enlace, "proveedor": "Google"}
    return {
        "marco": (f"https://www.openstreetmap.org/export/embed.html?bbox={lon - 0.006:.6f}%2C{lat - 0.004:.6f}%2C{lon + 0.006:.6f}%2C{lat + 0.004:.6f}"
                  f"&layer=mapnik&marker={lat:.6f}%2C{lon:.6f}"),
        "enlace": enlace, "proveedor": "OpenStreetMap",
    }


def uso(p: Any) -> Optional[str]:
    """Para qué se ofrece: ``"invertir"`` (hay un inquilino), ``"vivir"`` (desocupada o proyecto nuevo) o ``None`` si Buydepa no lo informa."""
    if not es_semi(p):
        return "vivir"
    return {"rented": "invertir", "vacant": "vivir"}.get(condicion(p))


def desglose_pie(p: Any, precio_uf: Any) -> Optional[Dict[str, Any]]:
    """El mismo esquema de ``texto_pie`` por partes, para dibujarlo en la ficha. ``None`` si faltan los porcentajes o el precio."""
    pct = porcentajes(externos(p))
    if pct is None or not isinstance(precio_uf, (int, float)) or isinstance(precio_uf, bool) or precio_uf <= 0:
        return None
    contado, financiado = pct
    cuotas = externos(p).get("maxInstallments")
    uf = lambda x: f"{_n(precio_uf * x / 100)} UF"
    return {"total_pct": f"{_n(contado + financiado)} %", "total": uf(contado + financiado), "contado_pct": f"{_n(contado)} %", "contado": uf(contado),
            "financiado_pct": f"{_n(financiado)} %", "financiado": uf(financiado), "cuotas": int(cuotas) if isinstance(cuotas, int) and cuotas > 0 else None,
            "nota": "Según información de Buydepa, sujeto a confirmación."}


def datos_del_item(item: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """``(datos_externos, datos_internos)`` de un departamento del listado de Buydepa. Todas las claves van siempre (con ``None`` si no vienen): un dato que dejó de venir no puede quedar viejo."""
    cuotas = _numero(item.get("maxInstallments"), 0, 600)
    condition = item.get("condition")
    externos_ = {
        "comuna": comuna_de_direccion(item.get("address")),
        "condition": condition if condition in ("vacant", "rented") else None,
        "studio": item.get("studio") if isinstance(item.get("studio"), bool) else None,
        "latitude": _numero(item.get("latitude"), -90, 90),
        "longitude": _numero(item.get("longitude"), -180, 180),
        "maxInstallments": int(cuotas) if cuotas is not None else None,
        "cashDownpaymentPercentage": _numero(item.get("cashDownpaymentPercentage"), 0, 100),
        "buydepaFinancingPercentage": _numero(item.get("buydepaFinancingPercentage"), 0, 100),
        "parkings": _cantidad(item.get("parkings")),
        "storages": _cantidad(item.get("storages")),
    }
    internos = {
        "slug": item.get("slug") if isinstance(item.get("slug"), str) else None,
        "realEstateAgency": item.get("realEstateAgency") if isinstance(item.get("realEstateAgency"), str) else None,
        "isExternal": item.get("isExternal") if isinstance(item.get("isExternal"), bool) else None,
        "tags": [t for t in item.get("tags") if isinstance(t, str)] if isinstance(item.get("tags"), list) else None,
        "relativeDiscountPercentage": _numero(item.get("relativeDiscountPercentage"), -1000, 1000),
        "hasInmersiveView": item.get("hasInmersiveView") if isinstance(item.get("hasInmersiveView"), bool) else None,
    }
    return externos_, internos


def porcentajes(datos: Any) -> Optional[Tuple[float, float]]:
    """``(al contado, financiado)`` en %, o ``None`` si falta alguno o la suma no es un pie posible."""
    d = datos if isinstance(datos, dict) else {}
    contado, financiado = _numero(d.get("cashDownpaymentPercentage"), 0, 100), _numero(d.get("buydepaFinancingPercentage"), 0, 100)
    if contado is None or financiado is None or not 0 < contado + financiado < 100:
        return None
    return contado, financiado


def pie_total_uf(datos: Any, precio_uf: Any) -> Optional[float]:
    """El pie total (contado + financiado) en UF para ese precio; ``None`` si faltan los porcentajes o el precio."""
    pct = porcentajes(datos)
    if pct is None or not isinstance(precio_uf, (int, float)) or isinstance(precio_uf, bool) or precio_uf <= 0:
        return None
    return round(precio_uf * (pct[0] + pct[1]) / 100, 2)


def _n(v: float) -> str:
    return (f"{round(v, 2):,.2f}".rstrip("0").rstrip(".")).replace(",", "§").replace(".", ",").replace("§", ".")


def texto_pie(p: Any, precio_uf: Any = None) -> Optional[str]:
    """El esquema del pie en palabras, con la nota «según información de Buydepa, sujeto a confirmación». Sin cuotas informadas (``maxInstallments`` 0 o vacío) no se mencionan cuotas."""
    pct = porcentajes(externos(p))
    if pct is None:
        return None
    contado, financiado = pct
    cuotas = externos(p).get("maxInstallments")
    precio = precio_uf if isinstance(precio_uf, (int, float)) and not isinstance(precio_uf, bool) and precio_uf > 0 else None
    monto = (lambda x: f" ({_n(precio * x / 100)} UF)") if precio else (lambda x: "")
    en_cuotas = f" en hasta {int(cuotas)} cuotas" if isinstance(cuotas, int) and cuotas > 0 else ""
    return (f"Pie total {_n(contado + financiado)} %{monto(contado + financiado)}: {_n(contado)} % al contado{monto(contado)} y {_n(financiado)} % financiado{monto(financiado)}{en_cuotas}, "
            f"{NOTA_BUYDEPA}.")
