"""Regiones y comunas de Chile con su ubicación aproximada, para el recomendador de proyectos («comuna cercana» y «misma región»). Funciones puras, sin red.

Las coordenadas son el centro aproximado de cada comuna (alcanza para decir «a unos 6 km»; no sirve para otra cosa). Están las comunas de la Región Metropolitana (menos «San Pedro», que se confunde con «San Pedro de la Paz» y «Portal de San Pedro») y las ciudades
más importantes de las demás regiones. Un proyecto en una comuna que no está aquí se queda sin ubicación precisa: su cercanía se trata como «sin dato» (nunca se inventa). Para agregar una
comuna basta una línea más en ``_COMUNAS``.
"""
import math
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

# (clave, nombre, número romano)
REGIONES: List[Tuple[str, str, str]] = [
    ("arica-y-parinacota", "Arica y Parinacota", "XV"), ("tarapaca", "Tarapacá", "I"), ("antofagasta", "Antofagasta", "II"), ("atacama", "Atacama", "III"),
    ("coquimbo", "Coquimbo", "IV"), ("valparaiso", "Valparaíso", "V"), ("metropolitana", "Metropolitana de Santiago", "RM"), ("ohiggins", "O'Higgins", "VI"),
    ("maule", "Maule", "VII"), ("nuble", "Ñuble", "XVI"), ("biobio", "Biobío", "VIII"), ("la-araucania", "La Araucanía", "IX"),
    ("los-rios", "Los Ríos", "XIV"), ("los-lagos", "Los Lagos", "X"), ("aysen", "Aysén", "XI"), ("magallanes", "Magallanes", "XII"),
]
NOMBRE_REGION = {k: n for k, n, _ in REGIONES}

# región → «Comuna;latitud;longitud» (una por línea)
_COMUNAS = {
    "metropolitana": """Alhué;-34.04;-71.09|Buin;-33.73;-70.74|Calera de Tango;-33.63;-70.78|Cerrillos;-33.50;-70.72|Cerro Navia;-33.42;-70.74|Colina;-33.20;-70.67|Conchalí;-33.38;-70.67
|Curacaví;-33.40;-71.14|El Bosque;-33.56;-70.68|El Monte;-33.68;-70.98|Estación Central;-33.46;-70.69|Huechuraba;-33.37;-70.64|Independencia;-33.42;-70.66|Isla de Maipo;-33.75;-70.90
|La Cisterna;-33.53;-70.66|La Florida;-33.52;-70.60|La Granja;-33.54;-70.62|La Pintana;-33.58;-70.63|La Reina;-33.45;-70.54|Lampa;-33.28;-70.88|Las Condes;-33.41;-70.57
|Lo Barnechea;-33.35;-70.52|Lo Espejo;-33.52;-70.69|Lo Prado;-33.44;-70.72|Macul;-33.49;-70.60|Maipú;-33.51;-70.76|María Pinto;-33.52;-71.12|Melipilla;-33.69;-71.21
|Ñuñoa;-33.46;-70.60|Padre Hurtado;-33.57;-70.82|Paine;-33.81;-70.74|Pedro Aguirre Cerda;-33.49;-70.67|Peñaflor;-33.61;-70.88|Peñalolén;-33.49;-70.53|Pirque;-33.67;-70.57
|Providencia;-33.43;-70.61|Pudahuel;-33.44;-70.76|Puente Alto;-33.61;-70.58|Quilicura;-33.36;-70.73|Quinta Normal;-33.43;-70.70|Recoleta;-33.41;-70.64|Renca;-33.40;-70.72
|San Bernardo;-33.59;-70.70|San Joaquín;-33.50;-70.62|San José de Maipo;-33.64;-70.35|San Miguel;-33.50;-70.65|San Ramón;-33.54;-70.64|Santiago;-33.45;-70.66
|Talagante;-33.66;-70.93|Tiltil;-33.08;-70.93|Vitacura;-33.39;-70.57""",
    "arica-y-parinacota": "Arica;-18.48;-70.31",
    "tarapaca": "Iquique;-20.21;-70.15|Alto Hospicio;-20.27;-70.10",
    "antofagasta": "Antofagasta;-23.65;-70.40|Calama;-22.46;-68.93|Mejillones;-23.10;-70.45",
    "atacama": "Copiapó;-27.37;-70.33|Vallenar;-28.58;-70.76",
    "coquimbo": "La Serena;-29.90;-71.25|Coquimbo;-29.95;-71.34|Ovalle;-30.60;-71.20|Illapel;-31.63;-71.17",
    "valparaiso": """Valparaíso;-33.05;-71.62|Viña del Mar;-33.02;-71.55|Quilpué;-33.05;-71.44|Villa Alemana;-33.04;-71.37|Concón;-32.93;-71.52|Quillota;-32.88;-71.25|Limache;-33.00;-71.28
|Olmué;-33.00;-71.18|La Calera;-32.78;-71.19|Los Andes;-32.83;-70.60|San Felipe;-32.75;-70.73|San Antonio;-33.59;-71.61|Casablanca;-33.32;-71.41""",
    "ohiggins": "Rancagua;-34.17;-70.74|Machalí;-34.18;-70.65|Rengo;-34.41;-70.86|San Fernando;-34.58;-70.99|Santa Cruz;-34.64;-71.37|Graneros;-34.07;-70.73|Requínoa;-34.29;-70.81",
    "maule": "Talca;-35.43;-71.66|Curicó;-34.98;-71.24|Linares;-35.85;-71.60|Cauquenes;-35.97;-72.32|Constitución;-35.33;-72.41",
    "nuble": "Chillán;-36.61;-72.10|Chillán Viejo;-36.63;-72.14|San Carlos;-36.42;-71.96|Bulnes;-36.74;-72.30",
    "biobio": """Concepción;-36.83;-73.05|Talcahuano;-36.72;-73.12|San Pedro de la Paz;-36.84;-73.11|Coronel;-37.03;-73.15|Hualpén;-36.79;-73.09|Chiguayante;-36.92;-73.03|Lota;-37.09;-73.16
|Penco;-36.74;-72.99|Tomé;-36.62;-72.96|Los Ángeles;-37.47;-72.35""",
    "la-araucania": "Temuco;-38.74;-72.59|Padre Las Casas;-38.77;-72.60|Villarrica;-39.28;-72.23|Pucón;-39.28;-71.98|Angol;-37.80;-72.71|Victoria;-38.23;-72.33|Lautaro;-38.53;-72.43",
    "los-rios": "Valdivia;-39.81;-73.25|La Unión;-40.30;-73.08|Panguipulli;-39.64;-72.33",
    "los-lagos": "Osorno;-40.57;-73.13|Puerto Montt;-41.47;-72.94|Puerto Varas;-41.32;-72.99|Castro;-42.48;-73.76|Ancud;-41.87;-73.83|Frutillar;-41.13;-73.05",
    "aysen": "Coyhaique;-45.57;-72.07|Puerto Aysén;-45.40;-72.70",
    "magallanes": "Punta Arenas;-53.16;-70.91|Puerto Natales;-51.73;-72.50",
}


def sin_tildes(texto: Any) -> str:
    """Minúsculas, sin tildes y con los espacios normalizados («Ñuñoa » → «nunoa»)."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", t).split())


def _armar() -> Dict[str, Dict[str, Any]]:
    salida: Dict[str, Dict[str, Any]] = {}
    for region, texto in _COMUNAS.items():
        for item in texto.replace("\n", "").split("|"):
            nombre, lat, lon = item.strip().split(";")
            salida[sin_tildes(nombre)] = {"nombre": nombre, "region": region, "lat": float(lat), "lon": float(lon)}
    return salida


COMUNAS: Dict[str, Dict[str, Any]] = _armar()
_POR_LARGO = sorted(COMUNAS, key=len, reverse=True)           # las más largas primero: «San Pedro de la Paz» antes que «San Pedro»

# Cómo se escribe a veces la región en una dirección («IV Región», «RM»…) → clave
_ROMANOS = {romano.lower(): clave for clave, _, romano in REGIONES}


def comuna_por_nombre(nombre: Any) -> Optional[Dict[str, Any]]:
    """La comuna con ese nombre (sin importar mayúsculas ni tildes), o ``None`` si no está en la lista."""
    return COMUNAS.get(sin_tildes(nombre))


def buscar_comuna(texto: Any) -> Optional[Dict[str, Any]]:
    """La comuna que menciona una dirección o texto libre («Av. Las Américas 4710, Alto Hospicio, Tarapacá» → Alto Hospicio). Se miran los tramos separados por comas del último al primero (la comuna
    suele ir al final, y así «Calle Santiago Concha, Ñuñoa» da Ñuñoa) y, si ninguno la nombra, el texto entero. ``None`` si no hay una comuna conocida."""
    partes = [p for p in str(texto or "").split(",") if p.strip()]
    for candidato in [*reversed(partes), str(texto or "")]:
        limpio = f" {sin_tildes(candidato)} "
        for clave in _POR_LARGO:
            if f" {clave} " in limpio:
                return COMUNAS[clave]
    return None


def region_de_texto(texto: Any) -> Optional[str]:
    """La región (clave) que nombra un texto: «IV Región», «RM», «Tarapacá»… ``None`` si no dice."""
    t = sin_tildes(texto)
    for clave, nombre, _ in REGIONES:
        if clave != "metropolitana" and f" {sin_tildes(nombre)} " in f" {t} ":
            return clave
    m = re.search(r"\b(xvi|xv|xiv|xii|xi|viii|vii|vi|iv|ix|iii|ii|x|v|i)\s+region\b", t)
    if m and m.group(1) in _ROMANOS:
        return _ROMANOS[m.group(1)]
    if re.search(r"\brm\b|\bregion metropolitana\b", t):
        return "metropolitana"
    return None


def distancia_km(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> Optional[float]:
    """Distancia en línea recta entre dos puntos (cada uno con ``lat`` y ``lon``), en km; ``None`` si falta alguno."""
    try:
        la1, lo1, la2, lo2 = (math.radians(float(x)) for x in (a["lat"], a["lon"], b["lat"], b["lon"]))
    except (TypeError, KeyError, ValueError):
        return None
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(h))


def comunas_de_region(region: str) -> List[str]:
    """Los nombres de las comunas de la región, en orden alfabético sin tildes."""
    return sorted((c["nombre"] for c in COMUNAS.values() if c["region"] == region), key=sin_tildes)


def lista_para_la_pagina() -> List[Dict[str, Any]]:
    """Lo que necesita el formulario: cada región con sus comunas."""
    return [{"clave": k, "nombre": n, "comunas": comunas_de_region(k)} for k, n, _ in REGIONES]
