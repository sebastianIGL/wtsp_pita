"""Lo que trae el detalle de Buydepa de una vivienda semi-nueva y puede mostrarse en la ficha: metros, piso, orientación, año, comodidades, gastos comunes y la descripción.

Se guarda en ``Proyecto.datos_externos["detalle"]``. La descripción viene escrita en la voz de Buydepa («Financiamos el pie…», «contamos con un área de créditos»): en nuestro sitio
sonaría como si lo ofreciéramos nosotros, así que **al mostrarla** se quitan las frases comerciales (el texto original queda guardado). Funciones puras: no leen ni escriben la base.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

VIGENCIA = timedelta(days=7)
DESCRIPCION_MAXIMA = 4000

ORIENTACIONES = {"N": "Norte", "S": "Sur", "E": "Oriente", "W": "Poniente", "NE": "Nororiente", "NW": "Norponiente", "SE": "Suroriente", "SW": "Surponiente"}
COMODIDADES = {
    "controlledAccess": "Acceso controlado", "multiPurposeRoom": "Sala multiuso", "barbecue": "Quincho", "pool": "Piscina", "gym": "Gimnasio", "laundry": "Lavandería",
    "playArea": "Juegos infantiles", "visitParking": "Estacionamiento de visitas", "greenArea": "Áreas verdes", "electricCarGate": "Portón eléctrico", "cinema": "Sala de cine",
    "solarPanel": "Paneles solares", "closedKitchen": "Cocina cerrada", "americanKitchen": "Cocina americana", "alarm": "Alarma", "intercom": "Citófono", "loggia": "Logia",
}
# Una frase con cualquiera de estas cosas es discurso de venta o una condición comercial de Buydepa: no se publica.
_COMERCIAL = re.compile(
    r"financi|cr[eé]dito|buydepa|contamos|nosotros|nuestr[oa]s? (área|equipo|financ|asesor|ejecutiv)|ofrecemos|entregamos|te ayud|ay[uú]dar(te|nos)|ag[eé]nda|cont[aá]cta(nos|te)|v[ií]sítanos|visítanos|tu visita|"
    r"comprarlo|comprar es|oportunidad|descuento|black|cyber|promoci[oó]n|en oferta|oferta (especial|exclusiva|imperdible|limitada)|sin inter[eé]s|\bcuotas?\b|\b(el|del|tu) pie\b|\bpie en\b|garant[ií]a|"
    r"rentab|plusval[ií]a|inversi[oó]n|inversionista|\binvertir\b|arriendo|precio|\bUF\b|\$|https?:|www\.|@|\+?56 ?9|^PDF$",
    re.IGNORECASE)


_FIN_DE_FRASE = re.compile(r"(?<=[.!?])\s+|(?<=[a-záéíóúñ)][.!?])(?=[A-ZÁÉÍÓÚÑ¡¿])")      # muchas vienen pegadas: «…con tina.No incluye bodega.»


def _numero(v: Any, minimo: float, maximo: float) -> Optional[float]:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not minimo <= v <= maximo:
        return None
    return v


def _entero(v: Any, minimo: int, maximo: int) -> Optional[int]:
    n = _numero(v, minimo, maximo)
    return int(n) if n is not None and n == int(n) else None


def desde_respuesta(d: Dict[str, Any], ahora: datetime) -> Dict[str, Any]:
    """``datos_externos["detalle"]`` a partir de la respuesta de ``/_web/apartments/{slug}``. Solo lo que puede publicarse: ni agencia, ni slug, ni arriendo."""
    a = d.get("apartment") if isinstance(d.get("apartment"), dict) else {}
    inversion = d.get("investment") if isinstance(d.get("investment"), dict) else {}
    venta = d.get("sellInfo") if isinstance(d.get("sellInfo"), dict) else {}
    descripcion = a.get("description")
    promociones = venta.get("promotions")
    comodidades = d.get("amenities")
    return {
        "interiorArea": _numero(a.get("interiorArea"), 1, 2000),
        "exteriorArea": _numero(a.get("exteriorArea"), 0, 2000),
        "floor": _entero(a.get("floor"), -5, 120),
        "orientation": a.get("orientation") if a.get("orientation") in ORIENTACIONES else None,
        "constructionYear": _entero(a.get("constructionYear"), 1900, 2100),
        "amenities": [x for x in comodidades if x in COMODIDADES] if isinstance(comodidades, list) else [],
        "description": descripcion[:DESCRIPCION_MAXIMA] if isinstance(descripcion, str) else None,
        "commonExpenses": _numero(inversion.get("commonExpenses"), 0, 5_000_000),
        "contributions": _numero(inversion.get("contributions"), 0, 20_000_000),
        "promotions": [x[:200] for x in promociones if isinstance(x, str)][:10] if isinstance(promociones, list) else [],
        "consultado_en": ahora.isoformat(),
    }


def guardado(p: Any) -> Dict[str, Any]:
    externos = (p or {}).get("datos_externos")
    d = externos.get("detalle") if isinstance(externos, dict) else None
    return d if isinstance(d, dict) else {}


def vencido(p: Any, ahora: datetime) -> bool:
    """True si nunca se consultó o la consulta tiene más de 7 días."""
    try:
        d = datetime.fromisoformat(str(guardado(p).get("consultado_en")).replace("Z", "+00:00"))
    except ValueError:
        return True
    return ahora - (d if d.tzinfo else d.replace(tzinfo=timezone.utc)) > VIGENCIA


def parrafos(texto: Any) -> List[str]:
    """La descripción en párrafos, sin las frases comerciales de Buydepa. Vacía si no queda nada que decir de la vivienda."""
    salida: List[str] = []
    for bloque in re.split(r"[\r\n]+", str(texto or "")):
        frases = [f.strip() for f in _FIN_DE_FRASE.split(re.sub(r"[ \t]+", " ", bloque).strip()) if f.strip()]
        quedan = " ".join(f for f in frases if not _COMERCIAL.search(f))
        if len(quedan) >= 4:
            salida.append(quedan)
    return salida


def descripcion(p: Any) -> List[str]:
    return parrafos(guardado(p).get("description"))


def _num(n: float) -> str:
    return f"{n:,.1f}".replace(",", "§").replace(".", ",").replace("§", ".").removesuffix(",0")


def metros(p: Any) -> List[Tuple[str, str]]:
    """``[("32 m²", "Área interior"), ("2 m²", "Área exterior")]``: solo las que vienen con valor."""
    d = guardado(p)
    return [(f"{_num(d[clave])} m²", rotulo) for clave, rotulo in (("interiorArea", "Área interior"), ("exteriorArea", "Área exterior")) if _numero(d.get(clave), 0.1, 2000)]


def piso(p: Any) -> Optional[int]:
    n = _entero(guardado(p).get("floor"), 1, 120)
    return n


def caracteristicas(p: Any) -> List[Tuple[str, str]]:
    """Las filas de «Características». Un dato que no viene (o en cero) no se muestra."""
    d = guardado(p)
    if not d:
        return []
    gastos, contribuciones = _numero(d.get("commonExpenses"), 1, 5_000_000), _numero(d.get("contributions"), 1, 20_000_000)
    pesos = lambda n: "$" + f"{int(round(n)):,}".replace(",", ".")
    filas = [
        ("Año de construcción", str(d["constructionYear"]) if d.get("constructionYear") else None),
        ("Orientación", ORIENTACIONES.get(d.get("orientation"))),
        ("Tipo de propiedad", "Departamento"),
        ("Gastos comunes (referenciales)", pesos(gastos) if gastos else None),
        ("Contribuciones", pesos(contribuciones) if contribuciones else None),
    ]
    return [(k, v) for k, v in filas if v]


def comodidades(p: Any) -> List[str]:
    return [COMODIDADES[x] for x in guardado(p).get("amenities") or [] if x in COMODIDADES]


def sin_interes(p: Any) -> bool:
    """Solo se dice «sin interés» si Buydepa lo anuncia para esa vivienda."""
    return any(re.search(r"cuotas\b.*sin inter[eé]s", str(x), re.IGNORECASE) for x in guardado(p).get("promotions") or [])
