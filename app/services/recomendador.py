"""Recomendador de proyectos («Encuentra tu proyecto»): dado el caso de una persona, qué proyectos le calzan y POR QUÉ, con números. Todo es referencial: no es una evaluación crediticia.

Decisiones del dueño (2026-12-20): un modelo con puntaje que acerque y explique con cifras (no solo filtros); la región y la comuna cercana importan; se muestra el valor en UF con su aproximado
en pesos y rangos en lo que depende del banco; lo usa el público (el ejecutivo no recomienda: vende lo que el cliente quiere); y se guarda de forma anónima cada consulta para poder entrenar
un modelo más adelante (``RecomendacionSolicitud`` y ``RecomendacionInteres``).

Cómo funciona (``recomendar``):
  1. **Filtros duros** (descartan): sin stock; el proyecto no acepta el subsidio de la persona (o la tipología está reservada a otro); el ahorro no alcanza; el sueldo no alcanza. Usan los mismos
     cálculos que ya tenemos: ``credito.dividendo_uf`` (tasa y plazo de la calculadora de crédito, tope del 30 % del sueldo para un banco y 25 % para una mutuaria) y la regla del pie de la
     calculadora de ahorro y pie (el pie se paga con ahorro + subsidio).
  2. **Casi calzan:** lo que falla por poco en UN solo criterio (hasta 25 % de ahorro o hasta 15 % de sueldo); se muestra con lo que le falta.
  3. **Puntaje de 0 a 100** con ``PESOS``: calce financiero, ubicación (misma comuna, comuna cercana, misma región), subsidio, entrega, tamaño y condiciones. Un criterio que no aplica (p. ej. el
     subsidio de quien no tiene) reparte su peso entre los demás.
  4. **Explicación:** tres razones con cifras por proyecto y el desglose del puntaje.
Funciones puras salvo ``candidatos`` y ``guardar_consulta``.
"""
import asyncio
import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Tuple

from app.clients.supabase import _supabase_request
from app.services import calculadora as calc
from app.services import credito
from app.services import ficha_proyecto as fp
from app.services import geografia as geo
from app.services import seminuevos as sn

logger = logging.getLogger("wtsp_pita")

VERSION = "v1-2026-12-20"
# Cuánto pesa cada criterio (suman 100). Se ajustan aquí; no hay que tocar nada más.
PESOS = {"calce": 35, "ubicacion": 25, "subsidio": 15, "entrega": 10, "tamano": 10, "condiciones": 5}
NOMBRES_FACTOR = {"calce": "Calce financiero", "ubicacion": "Ubicación", "subsidio": "Subsidio", "entrega": "Entrega", "tamano": "Tamaño", "condiciones": "Condiciones del proyecto"}
MAX_RECOMENDADOS, MAX_CASI = 3, 3
KM_MISMA_ZONA, KM_CERCANA = 5.0, 12.0                      # «comuna cercana»: hasta 5 km muy cerca; hasta 12 km cerca
TOLERANCIA_AHORRO = 0.25                                   # «casi»: le falta hasta el 25 % del ahorro que se pide
TOLERANCIA_SUELDO = 0.15                                   # «casi»: el dividendo pasa del tope hasta en un 15 %
RATIO_COMODO = 0.15                                        # dividendo ≤ 15 % del sueldo = holgura total (100 puntos)
SUBSIDIOS = ("ds1_t2", "ds1_t3", "ds19", "ninguno", "no_se")
_TIPO_DE_SUBSIDIO = {"ds1_t2": "ds1_t23", "ds1_t3": "ds1_t23", "ds19": "ds19"}                # lo que acepta un proyecto
_FICHA_DE_SUBSIDIO = {"ds1_t2": "ds1-tramo-2", "ds1_t3": "ds1-tramo-3", "ds19": "ds19-integracion-social"}
NOMBRE_SUBSIDIO = {"ds1_t2": "DS1 Tramo 2", "ds1_t3": "DS1 Tramo 3", "ds19": "DS19"}
ENTREGAS = ("inmediata", "futura", "indiferente")
TIPOS_VIVIENDA = ("nueva", "semi-nueva", "indiferente")
LEYENDA = ("Referencial: son estimaciones con las cifras de nuestros proyectos y una tasa de ejemplo. No es una evaluación crediticia ni una oferta de crédito; el banco o la mutuaria "
           "confirman tu caso, y el subsidio depende de tu postulación y de que califiques.")


# ── Formatos (es-CL) ──────────────────────────────────────────────────────────────────────────────

def fmt_uf(n: float) -> str:
    r = round(float(n) + 1e-9, 1)
    texto = f"{r:,.1f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return (texto[:-2] if texto.endswith(",0") else texto) + " UF"


def fmt_clp(n: float) -> str:
    return "$" + f"{int(round(float(n))):,}".replace(",", ".")


def clp_aprox(n: float) -> str:
    """«≈ $82,5 millones» o «≈ $350.000»: un aproximado, nunca una cifra exacta."""
    if n >= 1_000_000:
        return "≈ $" + f"{round(n / 100_000) / 10:,.1f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".").replace(",0", "") + " millones"
    return "≈ " + fmt_clp(round(n / 10_000) * 10_000)


def rango_clp(n: float, holgura: float = 0.08) -> str:
    """«entre $350.000 y $390.000»: lo que depende del banco se muestra como rango."""
    bajo, alto = round(n * (1 - holgura) / 10_000) * 10_000, round(n * (1 + holgura) / 10_000) * 10_000
    return f"entre {fmt_clp(bajo)} y {fmt_clp(alto)}"


def _num(v: Any) -> Optional[float]:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if n == n and n > 0 else None


def _acotar(x: float, bajo: float = 0.0, alto: float = 1.0) -> float:
    return max(bajo, min(alto, x))


# ── El caso de la persona ────────────────────────────────────────────────────────────────────────

def _entero(v: Any, minimo: int, maximo: int, campo: str) -> int:
    try:
        n = float(v)
    except (TypeError, ValueError):
        raise ValueError(f"Revisa «{campo}»: escribe un número.")
    if n != n or not minimo <= n <= maximo:
        raise ValueError(f"Revisa «{campo}»: debe estar entre {minimo:,} y {maximo:,}.".replace(",", "."))
    return int(round(n))


def normalizar_perfil(cuerpo: Any, uf_clp: Optional[float]) -> Dict[str, Any]:
    """Valida lo que escribió la persona y lo deja listo (``ValueError`` con un mensaje en español si algo no sirve)."""
    c = cuerpo if isinstance(cuerpo, dict) else {}
    sueldo = _entero(c.get("sueldo"), 200_000, 20_000_000, "sueldo mensual")
    unidad = str(c.get("ahorro_unidad") or "uf").lower()
    if unidad not in ("uf", "clp"):
        raise ValueError("Revisa «ahorro»: elige UF o pesos.")
    ahorro_bruto = _entero(c.get("ahorro"), 0, 2_000_000_000 if unidad == "clp" else 20_000, "ahorro")
    if unidad == "clp":
        if not uf_clp:
            raise ValueError("No pudimos leer la UF de hoy. Escribe tu ahorro en UF o intenta más tarde.")
        ahorro_uf = ahorro_bruto / uf_clp
    else:
        ahorro_uf = float(ahorro_bruto)
    subsidio = str(c.get("subsidio") or "")
    if subsidio not in SUBSIDIOS:
        raise ValueError("Elige tu subsidio (o «no lo sé»).")
    trabajo = str(c.get("trabajo") or "estable")
    if trabajo not in ("estable", "otro"):
        raise ValueError("Elige tu situación laboral.")
    entrega = str(c.get("entrega") or "indiferente")
    tipo = str(c.get("tipo") or "indiferente")
    if entrega not in ENTREGAS or tipo not in TIPOS_VIVIENDA:
        raise ValueError("Revisa tus preferencias de entrega y tipo de vivienda.")
    region = str(c.get("region") or "cualquiera")
    if region != "cualquiera" and region not in geo.NOMBRE_REGION:
        raise ValueError("Elige una región de la lista.")
    comunas: List[Dict[str, Any]] = []
    for nombre in (c.get("comunas") if isinstance(c.get("comunas"), list) else [])[:3]:
        encontrada = geo.comuna_por_nombre(nombre)
        if encontrada and encontrada not in comunas:
            comunas.append(encontrada)
    if region == "cualquiera" and comunas:
        region = comunas[0]["region"]                           # eligió una comuna: su región se da por elegida
    return {
        "sueldo": sueldo, "ahorro_uf": round(ahorro_uf, 2), "integrantes": _entero(c.get("integrantes"), 1, 12, "integrantes del grupo familiar"),
        "subsidio": subsidio, "trabajo": trabajo, "deuda": _entero(c.get("deuda") or 0, 0, 20_000_000, "deudas mensuales"),
        "region": None if region == "cualquiera" else region, "comunas": comunas, "entrega": entrega, "tipo": tipo,
    }


# ── Los proyectos ─────────────────────────────────────────────────────────────────────────────────

def armar_candidato(p: Dict[str, Any], slug: Optional[str]) -> Optional[Dict[str, Any]]:
    """Un proyecto público con lo que el recomendador necesita (solo tipologías activas y con stock). ``None`` si no se puede ofrecer."""
    if not slug or not fp.es_publico(p):
        return None
    semi = sn.es_semi(p)
    tipologias: List[Dict[str, Any]] = []
    for t in p.get("Tipologia") or []:
        if (t.get("estado") or "activo") != "activo":
            continue
        con_stock = [e for e in (t.get("EtapaTipologia") or []) if (fp._a_numero(e.get("stock")) or 0) > 0]
        valor = _num(t.get("valor_uf"))
        if not con_stock or not valor:
            continue
        entregas = set()
        for e in con_stock:
            if semi:
                if sn.condicion(p) == "vacant":
                    entregas.add("inmediata")
            else:
                x = calc._etapa(e.get("Etapa") or {}).get("entrega")
                if x:
                    entregas.add(x)
        tipologias.append({"nombre": str(t.get("nombre") or "Tipología"), "dormitorios": t.get("dormitorios"), "banos": t.get("banos"), "valor_uf": valor,
                           "monto_subsidio": _num(t.get("monto_subsidio")), "tipo_subsidio": t.get("tipo_subsidio") if t.get("tipo_subsidio") in ("ds19", "ds1_t23", "ambos") else None,
                           "entregas": sorted(entregas)})
    if not tipologias:
        return None
    ext = sn.externos(p) if semi else {}
    comuna = geo.comuna_por_nombre(sn.comuna(p)) if semi else geo.buscar_comuna(p.get("ubicacion"))
    punto = None
    if semi and isinstance(ext.get("latitude"), (int, float)) and isinstance(ext.get("longitude"), (int, float)):
        punto = {"lat": ext["latitude"], "lon": ext["longitude"]}
    elif comuna:
        punto = {"lat": comuna["lat"], "lon": comuna["lon"]}
    nombre_comuna = (comuna or {}).get("nombre") or (sn.comuna(p) if semi else None)
    imagenes = [u for u in (p.get("imagenes") or []) if isinstance(u, str)]
    if p.get("imagen_url"):
        imagenes.insert(0, p["imagen_url"])
    return {
        "slug": slug, "nombre": str(p.get("nombre") or "Proyecto"), "ubicacion": str(p.get("ubicacion") or "").strip(), "condicion": "semi-nueva" if semi else "nueva",
        "imagen": imagenes[0] if imagenes else None, "comuna": nombre_comuna, "region": (comuna or {}).get("region") or geo.region_de_texto(p.get("ubicacion")), "punto": punto,
        "acepta": {"ds19": bool(p.get("acepta_ds19")), "ds1_t23": bool(p.get("acepta_ds1_t23"))}, "pie_uf": _num(p.get("ahorro_minimo_uf")), "reserva_clp": _num(p.get("valor_reserva_clp")),
        "estacionamiento_obligatorio": bool(p.get("estacionamiento_obligatorio")), "tipologias": tipologias,
    }


_CACHE: Dict[str, Any] = {"ts": 0.0, "datos": None}
_TTL_S = 600


async def candidatos() -> List[Dict[str, Any]]:
    """Los proyectos públicos con stock, con caché de 10 minutos."""
    ahora = time.time()
    if _CACHE["datos"] is not None and ahora - _CACHE["ts"] < _TTL_S:
        return _CACHE["datos"]
    filas: List[Dict[str, Any]] = []
    completa = False
    while not completa:
        lote = await _supabase_request("GET", "/Proyecto", params={"select": fp._SELECT_FICHA, "activo": "eq.true", "order": "nombre.asc", "limit": "500", "offset": str(len(filas))}) or []
        filas += lote
        completa = len(lote) < 500
    slugs = await fp.slugs_por_id()
    datos = [x for x in (armar_candidato(p, slugs.get(str(p.get("id")))) for p in filas) if x]
    _CACHE.update({"ts": ahora, "datos": datos})
    return datos


# ── Evaluar una tipología ─────────────────────────────────────────────────────────────────────────

def _ahorro_requerido(pie: Optional[float], subsidio_monto: Optional[float], ahorro_min_subsidio: Optional[float]) -> Tuple[Optional[float], bool]:
    """``(ahorro que hay que reunir, depende_del_caso)``: la misma regla de la calculadora de ahorro y pie. El pie se paga con ahorro + subsidio: ahorro = pie − subsidio, pero nunca menos que el
    ahorro mínimo del subsidio. Si el mínimo depende del caso (DS19) y el subsidio cubre todo el pie, no se inventa una cifra."""
    if subsidio_monto and pie:
        resto = pie - subsidio_monto
        if ahorro_min_subsidio is not None:
            return max(ahorro_min_subsidio, resto), False
        return (resto, False) if resto > 0 else (None, True)
    if ahorro_min_subsidio is not None or pie is not None:
        return max(ahorro_min_subsidio or 0.0, pie or 0.0), False
    return None, False


def _dormitorios_ideales(integrantes: int) -> Tuple[int, ...]:
    return (0, 1, 2) if integrantes <= 1 else (1, 2) if integrantes == 2 else (2, 3) if integrantes <= 4 else (3, 4)


def _factor_ubicacion(c: Dict[str, Any], caso: Dict[str, Any]) -> Tuple[Optional[float], Dict[str, Any]]:
    """``(puntaje 0–1 o None si no aplica, detalle)``."""
    if not caso["region"] and not caso["comunas"]:
        return None, {"nivel": "sin_preferencia"}
    if not c["region"] and not c["punto"]:
        return 0.35, {"nivel": "sin_dato"}
    if caso["comunas"]:
        if any(c["comuna"] and geo.sin_tildes(x["nombre"]) == geo.sin_tildes(c["comuna"]) for x in caso["comunas"]):
            return 1.0, {"nivel": "misma_comuna"}
        distancias = [d for d in (geo.distancia_km(c["punto"], x) for x in caso["comunas"]) if d is not None]
        if distancias:
            km = min(distancias)
            if km <= KM_MISMA_ZONA:
                return 0.9, {"nivel": "cercana", "km": round(km)}
            if km <= KM_CERCANA:
                return 0.75, {"nivel": "cercana", "km": round(km)}
        if c["region"] is None:
            return 0.35, {"nivel": "sin_dato"}
        if c["region"] == caso["region"]:
            return 0.5, {"nivel": "misma_region"}
        return 0.1, {"nivel": "otra_region"}
    if c["region"] is None:
        return 0.35, {"nivel": "sin_dato"}
    if c["region"] == caso["region"]:
        return 0.8, {"nivel": "misma_region"}
    return 0.1, {"nivel": "otra_region"}


def evaluar_tipologia(c: Dict[str, Any], t: Dict[str, Any], caso: Dict[str, Any], uf: float, ahorro_min_subsidio: Dict[str, Optional[float]]) -> Dict[str, Any]:
    """Una tipología frente a un caso: ``{"estado": "ok" | "casi" | "no", "fallas": [...], ...cifras y factores}``."""
    sub = caso["subsidio"]
    tipo_acepta = _TIPO_DE_SUBSIDIO.get(sub)
    r: Dict[str, Any] = {"estado": "ok", "fallas": [], "faltante": None}
    # 1) subsidio
    monto = None
    if tipo_acepta:
        if not c["acepta"][tipo_acepta] or (t["tipo_subsidio"] in ("ds19", "ds1_t23") and t["tipo_subsidio"] != tipo_acepta):
            return {"estado": "no", "fallas": ["subsidio"], "faltante": None}
        if t["tipo_subsidio"] == tipo_acepta:
            monto = t["monto_subsidio"]
    elif sub == "ninguno":
        if t["tipo_subsidio"] == "ds1_t23" and c["acepta"]["ds19"]:
            return {"estado": "no", "fallas": ["reservada"], "faltante": None}          # reservada a quien ya tiene DS1 (misma regla del bot)
    else:                                                                                  # «no lo sé»: se mira con el mejor subsidio que le calce al proyecto
        if t["tipo_subsidio"] in ("ds19", "ds1_t23") and t["monto_subsidio"]:
            monto = t["monto_subsidio"]
    valor = t["valor_uf"]
    ahorro_min = ahorro_min_subsidio.get(sub) if tipo_acepta else None
    requerido, depende = _ahorro_requerido(c["pie_uf"], monto, ahorro_min)
    # 2) ahorro
    tiene = caso["ahorro_uf"]
    if requerido is not None and tiene < requerido:
        falta = requerido - tiene
        if falta <= requerido * TOLERANCIA_AHORRO:
            r["fallas"].append("ahorro")
            r["faltante"] = {"ahorro_uf": round(falta, 1)}
        else:
            return {"estado": "no", "fallas": ["ahorro"], "faltante": None}
    # 3) sueldo (crédito)
    pie_total = (requerido or 0.0) + (monto or 0.0)
    pie_pct = _acotar(pie_total / valor * 100, credito.PIE_PCT, 100)
    dividendo_uf = credito.dividendo_uf(valor, pie_pct)
    dividendo = dividendo_uf * uf
    tope = credito.RAZON_BANCO if caso["trabajo"] == "estable" else credito.RAZON_MUTUARIA
    ratio = (dividendo + caso["deuda"]) / caso["sueldo"]
    if ratio > tope:
        if ratio <= tope * (1 + TOLERANCIA_SUELDO):
            r["fallas"].append("sueldo")
            r["faltante"] = {**(r["faltante"] or {}), "sueldo_clp": round((dividendo + caso["deuda"]) / tope, -3)}
        else:
            return {"estado": "no", "fallas": ["sueldo"], "faltante": None}
    if len(r["fallas"]) > 1:
        return {"estado": "no", "fallas": r["fallas"], "faltante": None}
    r["estado"] = "casi" if r["fallas"] else "ok"
    # Cifras
    r.update({"valor_uf": valor, "subsidio_uf": monto, "ahorro_requerido_uf": None if requerido is None else round(requerido, 1), "ahorro_depende": depende,
              "dividendo_uf": round(dividendo_uf, 1), "dividendo_clp": dividendo, "ratio": ratio, "tope": tope, "pie_pct": round(pie_pct, 1)})
    # Factores (0–1); None = no aplica
    capacidad = _acotar((tope - ratio) / (tope - RATIO_COMODO))
    colchon = 0.5 if requerido is None else _acotar((tiene - requerido) / max(requerido, 1.0) / 0.5)
    ubic, det_ubic = _factor_ubicacion(c, caso)
    if sub == "ninguno":
        f_sub = None
    elif monto:
        f_sub = _acotar(monto / valor / 0.30) * (0.8 if sub == "no_se" else 1.0)
    elif sub == "no_se":
        f_sub = 0.4 if any(c["acepta"].values()) else 0.0
    else:
        f_sub = 0.4 if tipo_acepta else None
    entregas = t["entregas"]
    f_ent = 1.0 if caso["entrega"] == "indiferente" or caso["entrega"] in entregas else (0.5 if not entregas else 0.3)
    d = t.get("dormitorios")
    ideales = _dormitorios_ideales(caso["integrantes"])
    f_tam = 0.5 if not isinstance(d, (int, float)) else (1.0 if d in ideales else 0.5 if min(abs(d - x) for x in ideales) == 1 else 0.1)
    reserva = c["reserva_clp"]
    f_con = (0.5 if reserva is None else 1.0 if reserva <= 150_000 else 0.7 if reserva <= 400_000 else 0.4) * (0.7 if c["estacionamiento_obligatorio"] else 1.0)
    r["factores"] = {"calce": 0.7 * capacidad + 0.3 * colchon, "ubicacion": ubic, "subsidio": f_sub, "entrega": f_ent, "tamano": f_tam, "condiciones": f_con}
    r["detalle_ubicacion"] = det_ubic
    r["colchon_uf"] = None if requerido is None else round(tiene - requerido, 1)
    suma = sum(PESOS[k] for k, v in r["factores"].items() if v is not None)
    r["puntaje"] = round(100 * sum(PESOS[k] * v for k, v in r["factores"].items() if v is not None) / suma)
    r["pesos_efectivos"] = {k: round(100 * PESOS[k] / suma) for k, v in r["factores"].items() if v is not None}
    return r


# ── Las razones («por qué») ───────────────────────────────────────────────────────────────────────

def razones(c: Dict[str, Any], t: Dict[str, Any], r: Dict[str, Any], caso: Dict[str, Any], uf: float) -> List[str]:
    """Tres razones con cifras, la más importante primero."""
    salida: List[Tuple[float, str]] = []
    pct = round(r["ratio"] * 100)
    salida.append((10.0, f"Tu dividendo estimado sería {rango_clp(r['dividendo_clp'])} al mes (≈ {fmt_uf(r['dividendo_uf'])}), cerca del {pct} % de tu sueldo; el tope habitual es {round(r['tope'] * 100)} %."))
    if r["ahorro_requerido_uf"] is not None:
        sobra = r["colchon_uf"]
        extra = f" Tienes {fmt_uf(caso['ahorro_uf'])}: " + (f"te sobran {fmt_uf(sobra)}." if sobra >= 0 else f"te faltan {fmt_uf(-sobra)}.")
        salida.append((6.0, f"El ahorro que se pide es de unos {fmt_uf(r['ahorro_requerido_uf'])} ({clp_aprox(r['ahorro_requerido_uf'] * uf)}).{extra}"))
    elif r["ahorro_depende"]:
        salida.append((3.0, "El subsidio cubre el pie: el ahorro exacto que necesitas depende de tu caso."))
    if r["subsidio_uf"]:
        salida.append((5.0 + (r["factores"]["subsidio"] or 0), f"El proyecto informa unos {fmt_uf(r['subsidio_uf'])} de subsidio, cerca del {round(r['subsidio_uf'] / r['valor_uf'] * 100)} % del valor."))
    elif caso["subsidio"] not in ("ninguno",) and c["acepta"].get(_TIPO_DE_SUBSIDIO.get(caso["subsidio"], "")) is True:
        salida.append((2.0, f"Acepta {NOMBRE_SUBSIDIO.get(caso['subsidio'], 'tu subsidio')}, pero no informa el monto: confírmalo con la inmobiliaria."))
    u = r["detalle_ubicacion"]
    lugar = c["comuna"] or c["ubicacion"] or "ubicación por confirmar"
    textos = {"misma_comuna": f"Está en {lugar}, una de las comunas que elegiste.", "cercana": f"Está en {lugar}, a unos {u.get('km', '?')} km de una comuna que elegiste.",
              "misma_region": f"Está en {lugar}, en tu región ({geo.NOMBRE_REGION.get(c['region'], '')}).", "otra_region": f"Está en {lugar}, en otra región ({geo.NOMBRE_REGION.get(c['region'], '')}).",
              "sin_dato": "No tenemos su ubicación exacta: confírmala antes de decidir."}
    if u["nivel"] in textos:
        salida.append(({"misma_comuna": 8.0, "cercana": 7.0, "misma_region": 4.0}.get(u["nivel"], 9.0), textos[u["nivel"]]))
    d = t.get("dormitorios")
    if isinstance(d, (int, float)) and d in _dormitorios_ideales(caso["integrantes"]):
        salida.append((3.5, f"{int(d)} dormitorio{'s' if d != 1 else ''}: un buen tamaño para {caso['integrantes']} persona{'s' if caso['integrantes'] != 1 else ''}."))
    if caso["entrega"] != "indiferente" and caso["entrega"] in t["entregas"]:
        salida.append((3.0, "Entrega " + ("inmediata, como pediste." if caso["entrega"] == "inmediata" else "futura, como pediste.")))
    if caso["subsidio"] == "no_se" and r["subsidio_uf"]:
        salida.append((9.0, "Esto supone que calificas a un subsidio: revisa tu caso en Mi Camino."))
    salida.sort(key=lambda x: -x[0])
    return [x[1] for x in salida[:3]]


def que_falta(r: Dict[str, Any], uf: float) -> str:
    f = r["faltante"] or {}
    if "ahorro_uf" in f:
        return f"Te faltan unas {fmt_uf(f['ahorro_uf'])} de ahorro ({clp_aprox(f['ahorro_uf'] * uf)}) para este proyecto."
    if "sueldo_clp" in f:
        return f"Con un sueldo cercano a {fmt_clp(f['sueldo_clp'])} al mes calzarías: hoy el dividendo estimado queda un poco sobre el tope."
    return "Casi calza: revisa con un ejecutivo."


# ── Recomendar ────────────────────────────────────────────────────────────────────────────────────

def _clave_edificio(c: Dict[str, Any]) -> str:
    return geo.sin_tildes(c["ubicacion"]) if c["condicion"] == "semi-nueva" and c["ubicacion"] else c["slug"]


def _mejor(c: Dict[str, Any], caso: Dict[str, Any], uf: float, ahorro_min_subsidio: Dict[str, Optional[float]]) -> Tuple[Optional[Tuple[Dict[str, Any], Dict[str, Any]]], Optional[Tuple[Dict[str, Any], Dict[str, Any]]]]:
    """De un proyecto: su mejor tipología que calza y, si no hay, la que casi calza con menos falta."""
    ok, casi = None, None
    for t in c["tipologias"]:
        r = evaluar_tipologia(c, t, caso, uf, ahorro_min_subsidio)
        if r["estado"] == "ok" and (ok is None or r["puntaje"] > ok[1]["puntaje"]):
            ok = (t, r)
        elif r["estado"] == "casi" and (casi is None or r["puntaje"] > casi[1]["puntaje"]):
            casi = (t, r)
    return ok, casi


def _nombre_tipologia(c: Dict[str, Any], t: Dict[str, Any]) -> str:
    """El nombre de la tipología; en una semi-nueva, que la carga con la dirección como nombre, «2D1B» (dormitorios y baños) para no repetir la dirección."""
    d, b = t.get("dormitorios"), t.get("banos")
    if c["condicion"] == "semi-nueva" and isinstance(d, (int, float)) and isinstance(b, (int, float)):
        return f"{int(d)}D{int(b)}B"
    return t["nombre"]


def _tarjeta(c: Dict[str, Any], t: Dict[str, Any], r: Dict[str, Any], caso: Dict[str, Any], uf: float) -> Dict[str, Any]:
    return {
        "slug": c["slug"], "nombre": c["nombre"], "ruta": f"/viviendas/{c['slug']}", "imagen": c["imagen"], "comuna": c["comuna"], "region": geo.NOMBRE_REGION.get(c["region"]) if c["region"] else None,
        "condicion": c["condicion"], "tipologia": {"nombre": _nombre_tipologia(c, t), "dormitorios": t["dormitorios"], "banos": t["banos"]},
        "valor_uf": t["valor_uf"], "valor_uf_texto": fmt_uf(t["valor_uf"]), "valor_clp_aprox": clp_aprox(t["valor_uf"] * uf),
        "dividendo_texto": rango_clp(r["dividendo_clp"]), "ahorro_requerido_texto": None if r["ahorro_requerido_uf"] is None else fmt_uf(r["ahorro_requerido_uf"]),
        "subsidio_texto": None if not r["subsidio_uf"] else fmt_uf(r["subsidio_uf"]), "puntaje": r["puntaje"], "estado": r["estado"],
        "razones": razones(c, t, r, caso, uf) if r["estado"] == "ok" else [], "que_falta": que_falta(r, uf) if r["estado"] == "casi" else None,
        "factores": [{"clave": k, "nombre": NOMBRES_FACTOR[k], "peso": r["pesos_efectivos"][k], "puntaje": round(v * 100)} for k, v in r["factores"].items() if v is not None] if r["estado"] == "ok" else [],
    }


def recomendar(caso: Dict[str, Any], proyectos: List[Dict[str, Any]], uf: float, ahorro_min_subsidio: Dict[str, Optional[float]]) -> Dict[str, Any]:
    """``{"recomendados": [...], "casi": [...], "evaluados", "sin_resultados"}``. Una sola tarjeta por edificio o proyecto."""
    oks: List[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = []
    casis: List[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = []
    for c in proyectos:
        if caso["tipo"] != "indiferente" and c["condicion"] != caso["tipo"]:
            continue
        ok, casi = _mejor(c, caso, uf, ahorro_min_subsidio)
        if ok:
            oks.append((c, *ok))
        elif casi:
            casis.append((c, *casi))

    def una_por_edificio(lista, clave):
        vistos: Dict[str, Any] = {}
        for x in sorted(lista, key=clave):
            vistos.setdefault(_clave_edificio(x[0]), x)
        return sorted(vistos.values(), key=clave)

    oks = una_por_edificio(oks, lambda x: (-x[2]["puntaje"], x[0]["nombre"]))
    # La región importa: primero lo que está en su región o a pocos km; lo de otra región solo completa la lista
    if caso["region"]:
        cerca = [x for x in oks if x[2]["detalle_ubicacion"]["nivel"] in ("misma_comuna", "cercana", "misma_region")]
        resto = [x for x in oks if x not in cerca]
        oks = cerca + resto
    elegidos = oks[:MAX_RECOMENDADOS]
    casis = una_por_edificio([x for x in casis if _clave_edificio(x[0]) not in {_clave_edificio(e[0]) for e in elegidos}], lambda x: (0 if x[2]["detalle_ubicacion"]["nivel"] in ("misma_comuna", "cercana", "misma_region", "sin_preferencia") else 1, -x[2]["puntaje"], x[0]["nombre"]))
    return {"recomendados": [_tarjeta(c, t, r, caso, uf) for c, t, r in elegidos], "casi": [_tarjeta(c, t, r, caso, uf) for c, t, r in casis[:MAX_CASI]],
            "evaluados": len(proyectos), "sin_resultados": not elegidos}


# ── Guardar la consulta, sin datos personales, para poder entrenar un modelo más adelante ─────────────

def _banda(n: float, ancho: float) -> int:
    return int(n // ancho * ancho)


def registro_anonimo(caso: Dict[str, Any], resultado: Dict[str, Any], uf: float) -> Dict[str, Any]:
    """Lo que se guarda de una consulta: respuestas en BANDAS (nunca el valor exacto), la región y comunas elegidas y lo que se recomendó. Sin nombre, correo, teléfono ni IP."""
    return {
        "entradas": {"sueldo_banda": _banda(caso["sueldo"], 100_000), "ahorro_uf_banda": _banda(caso["ahorro_uf"], 10), "integrantes": caso["integrantes"], "subsidio": caso["subsidio"],
                     "trabajo": caso["trabajo"], "con_deudas": caso["deuda"] > 0, "deuda_banda": _banda(caso["deuda"], 50_000), "region": caso["region"],
                     "comunas": [x["nombre"] for x in caso["comunas"]], "entrega": caso["entrega"], "tipo": caso["tipo"]},
        "resultados": {"recomendados": [{"slug": x["slug"], "tipologia": x["tipologia"]["nombre"], "puntaje": x["puntaje"], "valor_uf": x["valor_uf"]} for x in resultado["recomendados"]],
                       "casi": [{"slug": x["slug"], "tipologia": x["tipologia"]["nombre"], "puntaje": x["puntaje"]} for x in resultado["casi"]], "evaluados": resultado["evaluados"]},
        "version": VERSION, "uf": round(uf, 2),
    }


async def guardar_consulta(consulta_id: str, caso: Dict[str, Any], resultado: Dict[str, Any], uf: float) -> None:
    """Nunca lanza: si la tabla aún no existe (falta el SQL) o la base falla, la persona recibe igual su recomendación."""
    try:
        await _supabase_request("POST", "/RecomendacionSolicitud", json={"id": consulta_id, **registro_anonimo(caso, resultado, uf)}, extra_headers={"Prefer": "return=minimal"})
    except Exception as e:
        logger.info("Recomendador | no se guardó la consulta (%s)", type(e).__name__)


async def guardar_interes(consulta_id: str, slug: str) -> None:
    """Anota qué proyecto abrió la persona desde su recomendación. Nunca lanza."""
    try:
        await _supabase_request("POST", "/RecomendacionInteres", json={"solicitud_id": consulta_id, "slug": slug[:120]}, extra_headers={"Prefer": "return=minimal"})
    except Exception as e:
        logger.info("Recomendador | no se guardó el interés (%s)", type(e).__name__)


_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def id_valido(v: Any) -> bool:
    return isinstance(v, str) and bool(_UUID.match(v))


def nuevo_id() -> str:
    return str(uuid.uuid4())


async def consultar(cuerpo: Any) -> Dict[str, Any]:
    """Todo el recorrido de una consulta pública: UF y subsidios, caso, recomendación y registro anónimo. ``ValueError`` con el mensaje para la persona si algo no sirve."""
    datos = await calc.subsidios()
    uf = (datos.get("uf") or {}).get("valor")
    if not uf:
        raise ValueError("No pudimos leer la UF de hoy. Intenta de nuevo en unos minutos.")
    caso = normalizar_perfil(cuerpo, uf)
    ahorro_min = {k: next((s["ahorro_uf"] for s in datos["subsidios"] if s["slug"] == ficha), None) for k, ficha in _FICHA_DE_SUBSIDIO.items()}
    resultado = recomendar(caso, await candidatos(), uf, ahorro_min)
    consulta_id = nuevo_id()
    asyncio.ensure_future(guardar_consulta(consulta_id, caso, resultado, uf))
    return {"id": consulta_id, "version": VERSION, "uf": datos["uf"], "leyenda": LEYENDA, "pesos": {NOMBRES_FACTOR[k]: v for k, v in PESOS.items()}, **resultado}
