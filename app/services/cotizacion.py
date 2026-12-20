"""Cotización de una vivienda para un cliente: los números, el PDF, el correo y el mensaje de WhatsApp (botón «Cotizar» del panel).

Los números son los mismos que ve el banco en el correo de evaluación (``app/services/evaluacion_email.py``): valor de la tipología, subsidio que informa la inmobiliaria y
ahorro del cliente. Regla del dueño: **pie = ahorro + subsidio** y crédito = valor − pie (nunca menos de cero). Todo es referencial y está en UF; los pesos son aproximados y solo
se muestran si se pudo leer la UF del día (nunca se inventa un valor).

``armar`` y lo que viene después son funciones puras sobre un diccionario de datos: se pueden probar sin base de datos y la «foto» que queda guardada de cada envío
(columna ``valores`` de ``Cotizacion``) alcanza para reconstruir el mismo PDF.
"""
import io
from pathlib import Path
import re
import unicodedata
from datetime import date
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as _xml

from app.clients.supabase import _supabase_request
from app.core.errors import AppError
from app.services import ficha_proyecto as fp
from app.services import renta
from app.services import seminuevos as sn

_MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
_MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
_CONDICION = {"nueva": "Nueva", "semi-nueva": "Semi-nueva"}
DESCARGO = ("Cotización referencial, sujeta a disponibilidad, evaluación crediticia y aprobación del subsidio. No constituye promesa de compraventa ni oferta de crédito.")
DESCARGO_CORREO = "Cotización referencial, sujeta a evaluación bancaria, subsidio y disponibilidad."
MAX_CAPTION_WHATSAPP = 1024
ASUNTO_MAX = 150

# Documentos que se le piden al cliente según su tipo (salen en el correo, el WhatsApp y el PDF). Los mismos que ya usan la evaluación y el bot: se cambian solo aquí.
# Páginas oficiales donde la persona obtiene el certificado (el enlace «Obtener certificado» de la lista); se cambian aquí.
ENLACE_RSH = "https://www.chileatiende.gob.cl/fichas/42344-registro-social-de-hogares-rsh-y-cartola-hogar"
ENLACE_CMF = "https://www.chileatiende.gob.cl/fichas/2614-informe-de-deudas-del-sistema-financiero"
ENLACE_CARPETA = "https://www.chileatiende.gob.cl/fichas/3262-carpeta-tributaria-electronica"
# Cada documento: (tipo con que se guarda en el CRM —para saber si ya lo entregó—, texto, enlace para obtenerlo, opcional). Los «si tienes» son opcionales: no se dan por entregados ni cuentan como faltantes.
_PERSONALES = [("carnet_identidad", "Cédula de identidad por ambos lados.", None, False),
               ("certificado_rsh", "Cartola actualizada del Registro Social de Hogares.", ENLACE_RSH, False),
               ("informe_deudas", "Informe de deudas CMF.", ENLACE_CMF, False),
               (None, "Título profesional o técnico, si tienes (BancoEstado).", None, True),
               (None, "Certificado de Anotaciones Vigentes, si tienes vehículo.", None, True)]
_LIQUIDACIONES = ("liquidacion_sueldo", "Últimas 6 liquidaciones de sueldo.", None, False)
_AFP = ("certificado_afp", "Certificado AFP de las últimas 12 cotizaciones (con RUT del empleador).", None, False)
_ANTIGUEDAD = ("antiguedad_laboral", "Certificado de antigüedad laboral emitido por la empresa.", None, False)
# Trabajador independiente: lista entregada por el dueño (2026-12-20). No lleva liquidaciones ni certificado AFP. ``{f29}`` se reemplaza por el mes de dos meses atrás (el último F29 que
# con seguridad ya está declarado): en diciembre dice «octubre», como lo pidió, y avanza solo cada mes. Los que no tienen un tipo en el CRM se piden siempre.
_INDEPENDIENTE = [("carpeta_tributaria_sii", "Carpeta tributaria para créditos del SII (que aparezca el F29 de {f29}).", ENLACE_CARPETA, False),
                  (None, "Carpeta tributaria del titular como persona natural.", None, False),
                  ("declaracion_anual_impuestos", "Últimas 2 declaraciones anuales de impuesto a la renta (F22).", None, False),
                  (None, "Formularios 29 (IVA/PPM) de los últimos 12 meses.", None, False),
                  (None, "Comprobantes de pago de impuestos (F29) de los últimos 6 meses.", None, False),
                  (None, "Inicio de actividades en el SII.", None, False),
                  (None, "Aceptación de la declaración anual de impuestos de los últimos 2 años.", None, False)]
# tipo de cliente → (nombre en la lista, perfil que lee el cliente, grupos de documentos)
DOCUMENTOS_POR_TIPO: Dict[str, Tuple[str, str, List[Tuple[str, List[tuple]]]]] = {
    "dependiente": ("Dependiente", "Trabajador dependiente", [("Antecedentes personales", _PERSONALES), ("Antecedentes laborales", [_LIQUIDACIONES, _AFP, _ANTIGUEDAD])]),
    "independiente": ("Independiente", "Trabajador independiente", [("Antecedentes personales", _PERSONALES), ("Antecedentes laborales", _INDEPENDIENTE)]),
    "fuerza_armada": ("Fuerzas Armadas", "Fuerzas Armadas", [("Antecedentes personales", _PERSONALES), ("Antecedentes laborales", [_LIQUIDACIONES])]),
}


def mes_f29(hoy: date) -> str:
    """El nombre del mes de dos meses atrás."""
    return _MESES_LARGOS[(hoy.month - 3) % 12]


def textos_documentos(tipo: str, hoy: Optional[date] = None) -> List[str]:
    """Todos los documentos de ese tipo de cliente, sin el punto final (para la lista de la ventana)."""
    f29 = mes_f29(hoy or date.today())
    return [texto.replace("{f29}", f29).rstrip(".") for _, items in DOCUMENTOS_POR_TIPO[tipo][2] for _, texto, _, _ in items]
DESCUENTOS = ("uf", "pct", "clp")                  # en UF, en porcentaje o en pesos (los pesos se pasan a UF con la UF del día)
# Va con asterisco junto al descuento (texto pedido por el dueño, 2026-12-05: sin decir cuántas unidades ni hasta cuándo)
NOTA_OFERTA = "* Unidades limitadas. Oferta sujeta a stock disponible y por tiempo limitado."


# ── Formato ───────────────────────────────────────────────────────────────────

def fmt_uf(n: Any) -> str:
    """1.234,5 UF (un decimal, sin «,0»); el mismo criterio de la calculadora."""
    r = round(float(n) + 1e-9, 1)
    texto = f"{r:,.1f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return (texto[:-2] if texto.endswith(",0") else texto) + " UF"


def fmt_clp(n: Any) -> str:
    return "$" + f"{int(round(float(n))):,}".replace(",", ".")


def clp_exacto(uf: Optional[float], valor_uf: Optional[float]) -> Optional[int]:
    """Pesos al peso más cercano (lo que ve el cliente; la nota al pie dice que son equivalencias aproximadas), o None si no hay UF del día."""
    if uf is None or not valor_uf:
        return None
    return int(round(uf * valor_uf))


def clp_aprox(uf: Optional[float], valor_uf: Optional[float]) -> Optional[int]:
    """Pesos aproximados (a los mil más cercanos), o None si no hay UF del día."""
    if uf is None or not valor_uf:
        return None
    return int(round(uf * valor_uf / 1000.0)) * 1000


def fecha_larga(iso: str) -> str:
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{d:02d} {_MESES[m - 1]} {y}"


def _limpio(texto: Any, largo: int = 200) -> str:
    """Texto de una persona listo para mostrar: una sola línea, sin caracteres de control, de largo acotado."""
    t = re.sub(r"[\x00-\x1f\x7f]+", " ", str(texto if texto is not None else "")).strip()
    return re.sub(r"\s{2,}", " ", t)[:largo]


def _latin(texto: str) -> str:
    """El PDF usa la tipografía Helvetica estándar (Latin-1/Windows): lo que no cabe ahí se reemplaza por «?» en vez de salir como un cuadrado."""
    return texto.encode("cp1252", errors="replace").decode("cp1252")


def nombre_archivo(cot: Dict[str, Any]) -> str:
    """Nombre del PDF adjunto: sin tildes ni caracteres raros (algunos programas de correo y WhatsApp los muestran mal)."""
    base = unicodedata.normalize("NFKD", f"Cotizacion {cot['proyecto']['nombre']} {cot['tipologia']['nombre']}").encode("ascii", errors="ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_")[:80] + ".pdf"


# ── Datos y armado ────────────────────────────────────────────────────────────

async def cargar(cliente_id: int) -> Dict[str, Any]:
    """Lee de la base lo que hace falta para cotizar: el cliente, su proyecto (con la inmobiliaria) y su tipología y etapa."""
    filas = await _supabase_request("GET", "/Cliente", params={"id": f"eq.{cliente_id}", "select": "*", "limit": "1"}) or []
    if not filas:
        raise AppError("Cliente no encontrado", 404)
    cliente = filas[0]
    proyecto = None
    if cliente.get("proyecto_id"):
        pf = await _supabase_request("GET", "/Proyecto", params={"id": f"eq.{cliente['proyecto_id']}", "select": "*,Inmobiliaria(nombre)", "limit": "1"}) or []
        proyecto = pf[0] if pf else None
        if proyecto:
            proyecto.pop("datos_internos", None)          # nunca sale de la base hacia la cotización
    et = None
    if cliente.get("etapa_tipologia_id"):
        ef = await _supabase_request("GET", "/EtapaTipologia", params={"id": f"eq.{cliente['etapa_tipologia_id']}", "select": "Tipologia(*),Etapa(*)", "limit": "1"}) or []
        et = ef[0] if ef else None
    precio = ((et or {}).get("Tipologia") or {}).get("valor_uf")
    return {"cliente": cliente, "proyecto": proyecto, "et": et, "renta": await renta.del_proyecto(cliente.get("proyecto_id"), proyecto, fp._a_numero(precio))}


def primer_nombre(nombre: Any) -> str:
    """«Ariel» de «ARIEL PÉREZ SOTO»: el primer nombre, con la primera letra en mayúscula si venía todo en mayúsculas o todo en minúsculas."""
    primero = (_limpio(nombre, 60).split(" ") or [""])[0]
    return primero[:1].upper() + primero[1:].lower() if primero and (primero.isupper() or primero.islower()) else primero


def fmt_celular(celular: Any) -> str:
    """+56 9 4025 6435 (celular chileno); si no calza con ese formato, tal cual."""
    digitos = re.sub(r"\D", "", str(celular or ""))
    if len(digitos) == 11 and digitos.startswith("569"):
        return f"+56 9 {digitos[3:7]} {digitos[7:]}"
    if len(digitos) == 9 and digitos.startswith("9"):
        return f"+56 9 {digitos[1:5]} {digitos[5:]}"
    return str(celular or "")


def fmt_fecha_corta(iso: Any) -> str:
    return f"{str(iso)[8:10]}/{str(iso)[5:7]}/{str(iso)[:4]}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(iso or "")) else ""


def _positivo(v: Any) -> Optional[float]:
    n = fp._a_numero(v)
    return n if n is not None and n > 0 else None


def fmt_pct(n: Any) -> str:
    """12,5 · 7,25 · 10 (hasta dos decimales, sin ceros de más)."""
    texto = f"{round(float(n) + 1e-9, 2):.2f}".replace(".", ",")
    return texto[:-3] if texto.endswith(",00") else (texto[:-1] if texto.endswith("0") else texto)


def leer_descuento(tipo: Any, valor: Any) -> Optional[Tuple[str, float]]:
    """El descuento que escribió la persona: ``("uf"|"pct"|"clp", número)`` o ``None`` si no puso ninguno. ``AppError`` 400 si no sirve."""
    texto = str(valor if valor is not None else "").strip().replace(",", ".")
    if texto in ("", "0"):
        return None
    if tipo not in DESCUENTOS:
        raise AppError("Elige si el descuento es en UF, en pesos o en porcentaje.", 400)
    n = fp._a_numero(texto)
    if n is None or not 0 <= n < (10_000_000_000 if tipo == "clp" else 1_000_000):
        raise AppError("El descuento debe ser un número mayor que cero.", 400)
    if n == 0:
        return None
    if tipo == "pct" and n >= 100:
        raise AppError("El descuento en porcentaje debe ser menor que 100.", 400)
    return tipo, n


def leer_tipo_cliente(valor: Any) -> Optional[str]:
    """El tipo de cliente elegido (define qué documentos se le piden), o ``None`` si no se indicó. ``AppError`` 400 si no es de la lista."""
    if valor in (None, ""):
        return None
    if valor not in DOCUMENTOS_POR_TIPO:
        raise AppError("Elige el tipo de cliente de la lista.", 400)
    return valor


def _rebaja(lista: float, descuento: Optional[Tuple[str, float]], ufv: Optional[float], de_que: str) -> Optional[Dict[str, Any]]:
    """El descuento de UN producto en UF (``{"uf", "pct", "clp"}``), o ``None`` si no hay. ``AppError`` 400 si no se puede calcular o no puede ser igual o mayor al valor del producto."""
    if not descuento:
        return None
    tipo, n = descuento
    if tipo == "pct":
        uf, pct, clp = round(lista * n / 100.0, 2), n, None
    elif tipo == "clp":
        if not ufv:
            raise AppError("No se pudo leer la UF del día: escribe el descuento en UF o en porcentaje.", 400)
        uf, pct, clp = n / ufv, None, n                 # sin redondear: al volver a pesos sale justo lo que escribió la persona
    else:
        uf, pct, clp = float(n), None, None
    if uf >= lista:
        raise AppError(f"El descuento no puede ser igual o mayor al valor {de_que} ({fmt_uf(lista)}).", 400)
    return {"uf": uf, "pct": pct, "clp": clp}


def armar(datos: Dict[str, Any], usuario: Optional[Dict[str, Any]], uf: Optional[Dict[str, Any]], hoy: date, con_estacionamiento: bool = False,
          descuento: Optional[Tuple[str, float]] = None, tipo_cliente: Optional[str] = None, con_bodega: bool = False,
          descuento_estacionamiento: Optional[Tuple[str, float]] = None, descuento_bodega: Optional[Tuple[str, float]] = None, recibidos: Optional[Any] = None) -> Dict[str, Any]:
    """La cotización lista para mostrar, enviar y guardar. Si falta algo imprescindible lanza ``AppError`` con el mensaje para la persona.
    ``con_estacionamiento``: la persona eligió agregarlo (solo cuenta si el proyecto tiene valor de estacionamiento); si el proyecto lo exige, va siempre. Con estacionamiento el valor final es
    vivienda + estacionamiento y el crédito se calcula sobre ese valor.
    ``descuento`` (oferta que pone el ejecutivo, de ``leer_descuento``): rebaja el valor de la vivienda; el estacionamiento y la bodega tienen el suyo (``descuento_estacionamiento`` y ``descuento_bodega``,
    que solo cuentan si ese producto va incluido). ``con_bodega``: igual que el estacionamiento, solo cuenta si el proyecto tiene valor de bodega. ``tipo_cliente``: agrega la lista de documentos que se
    le piden, sin los tipos que ya están en ``recibidos`` (lo que el cliente ya entregó)."""
    c, p, et = datos["cliente"], datos.get("proyecto") or {}, datos.get("et")
    if not et or not (et.get("Tipologia") or {}):
        raise AppError("El cliente no tiene tipología y etapa asignadas. Edítalo y elige la tipología y la etapa antes de cotizar.", 400)
    tip, etapa = et.get("Tipologia") or {}, et.get("Etapa") or {}
    valor = _positivo(tip.get("valor_uf"))
    if valor is None:
        raise AppError("La tipología del cliente no tiene valor en UF. Complétalo en «Tipologías» antes de cotizar.", 400)
    subsidio = _positivo(tip.get("monto_subsidio"))
    ahorro = fp._a_numero(c.get("ahorro_uf"))
    ahorro = ahorro if ahorro is not None and ahorro >= 0 else None
    estac = _positivo(p.get("valor_estacionamiento_uf"))
    obligatorio = bool(p.get("estacionamiento_obligatorio"))
    incluye_estac = bool(estac) and (obligatorio or bool(con_estacionamiento))
    bodega = _positivo(p.get("valor_bodega_uf"))
    incluye_bodega = bool(bodega) and bool(con_bodega)
    ufv_dia = float(uf["valor"]) if uf and uf.get("valor") else None
    rebaja = _rebaja(valor, descuento, ufv_dia, "de la vivienda")
    rebaja_estac = _rebaja(estac, descuento_estacionamiento, ufv_dia, "del estacionamiento") if incluye_estac else None
    rebaja_bodega = _rebaja(bodega, descuento_bodega, ufv_dia, "de la bodega") if incluye_bodega else None
    valor_venta = valor - (rebaja["uf"] if rebaja else 0.0)
    estac_final = (estac - (rebaja_estac["uf"] if rebaja_estac else 0.0)) if incluye_estac else 0.0
    bodega_final = (bodega - (rebaja_bodega["uf"] if rebaja_bodega else 0.0)) if incluye_bodega else 0.0
    valor_final = valor_venta + estac_final + bodega_final
    pie = None if ahorro is None else ahorro + (subsidio or 0.0)
    credito = None if pie is None else max(0.0, valor_final - pie)
    minimo = _positivo(p.get("ahorro_minimo_uf"))
    falta = None if (minimo is None or ahorro is None) else max(0.0, minimo - ahorro)

    avisos: List[str] = []
    if subsidio is None:
        avisos.append("Esta cotización no incluye subsidio: la inmobiliaria no informa un monto para esta tipología.")
    if ahorro is None:
        avisos.append("No hay ahorro registrado para este cliente: no se calculan el pie ni el crédito.")
    nota_pie = sn.texto_pie(p, valor_venta) if sn.es_semi(p) else None
    if nota_pie:
        avisos.append(nota_pie)                          # en una semi-nueva el pie no es todo al contado: no se dice «faltarían X»
    elif falta:
        avisos.append(f"El proyecto pide un ahorro mínimo de {fmt_uf(minimo)}: faltarían {fmt_uf(falta)}.")

    usuario = usuario or {}
    ufv = None
    if uf and uf.get("valor"):
        ufv = {"valor": float(uf["valor"]), "fecha": str(uf.get("fecha") or "")}
    dorm, banos = tip.get("dormitorios"), tip.get("banos")
    detalle_tip = " · ".join(x for x in (f"{dorm} dormitorio{'s' if str(dorm) != '1' else ''}" if dorm not in (None, "") else "", f"{banos} baño{'s' if str(banos) != '1' else ''}" if banos not in (None, "") else "") if x)
    cot = {
        "emitida": hoy.isoformat(),
        "cliente": {"nombre": _limpio(c.get("Contacto")) or "Cliente", "primer_nombre": primer_nombre(c.get("Contacto")) or "Cliente", "rut": _limpio(c.get("Rut"), 20) or None, "correo": _limpio(c.get("Correo") or c.get("email"), 120) or None,
                    "telefono": _limpio(c.get("Telefono"), 30) or None},
        "proyecto": {"nombre": _limpio(p.get("nombre")) or "Proyecto", "ubicacion": _limpio(p.get("ubicacion")) or None,
                     "inmobiliaria": _limpio((p.get("Inmobiliaria") or {}).get("nombre")) or None,
                     "condicion": _CONDICION.get(p.get("condicion_propiedad") or "nueva", "Nueva"), "entrega": sn.texto_entrega(p) if sn.es_semi(p) else fp._entrega(etapa)},
        "tipologia": {"nombre": _limpio(tip.get("nombre")) or "Tipología", "detalle": detalle_tip or None,
                      "etiqueta": (f"{dorm}D + {banos}B" if dorm not in (None, "") and banos not in (None, "") else None) or _limpio(tip.get("nombre")) or "Tipología"},
        "montos": {"valor_uf": valor, "subsidio_uf": subsidio, "ahorro_uf": ahorro, "pie_uf": pie, "credito_uf": credito, "ahorro_minimo_uf": minimo, "falta_ahorro_uf": falta,
                   "reserva_clp": _positivo(p.get("valor_reserva_clp")), "reserva_uf": _positivo(p.get("valor_reserva_uf")),
                   "estacionamiento_uf": estac, "estacionamiento_obligatorio": obligatorio, "con_estacionamiento": incluye_estac, "valor_final_uf": valor_final,
                   "bodega_uf": bodega, "con_bodega": incluye_bodega},
        "uf": ufv,
        "ejecutivo": {"nombre": _limpio(usuario.get("nombre")) or None, "correo": _limpio(usuario.get("email_alias") or usuario.get("correo"), 120) or None,
                      "celular": _limpio(usuario.get("celular"), 30) or None},
        "avisos": avisos,
        "renta": datos.get("renta"),
    }
    for prefijo, r, final in (("", rebaja, valor_venta), ("estacionamiento_", rebaja_estac, estac_final), ("bodega_", rebaja_bodega, bodega_final)):
        if r:
            cot["montos"].update({f"{prefijo}descuento_uf": r["uf"], f"{prefijo}descuento_pct": r["pct"], f"{prefijo}descuento_clp": r["clp"]})
            cot["montos"]["valor_con_descuento_uf" if not prefijo else f"{prefijo}final_uf"] = final
    if rebaja or rebaja_estac or rebaja_bodega:
        cot["nota_oferta"] = NOTA_OFERTA
    if tipo_cliente:
        nombre_tipo, perfil, grupos_def = DOCUMENTOS_POR_TIPO[tipo_cliente]
        tienen = set(recibidos or ())
        grupos = [{"titulo": titulo, "items": [{"texto": texto.replace("{f29}", mes_f29(hoy)), "recibido": bool(k and k in tienen), "enlace": None if (k and k in tienen) else enlace, "opcional": opcional}
                                                for k, texto, enlace, opcional in items]} for titulo, items in grupos_def]
        todos = [x for g in grupos for x in g["items"]]
        cot["documentos"] = {"tipo": tipo_cliente, "nombre": nombre_tipo, "perfil": perfil, "grupos": grupos,
                             "lista": [x["texto"].rstrip(".") for x in todos if not x["recibido"] and not x["opcional"]], "recibidos": [x["texto"].rstrip(".") for x in todos if x["recibido"]]}
    return cot


_PRODUCTOS = {"": "Descuento de oferta", "estacionamiento_": "Descuento estacionamiento", "bodega_": "Descuento bodega"}


def rotulo_descuento(m: Dict[str, Any], prefijo: str = "") -> str:
    """«Descuento de oferta (12,5 %) *»: con el porcentaje o los pesos que escribió la persona (en UF no hace falta, el monto ya sale al lado)."""
    pct, clp = m.get(f"{prefijo}descuento_pct"), m.get(f"{prefijo}descuento_clp")
    return _PRODUCTOS[prefijo] + (f" ({fmt_pct(pct)} %)" if pct else (f" ({fmt_clp(clp)})" if clp else "")) + " *"


def filas_resumen(cot: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Las líneas del resumen financiero: ``{rotulo, uf, pesos, destacada}`` en el orden en que se muestran: la vivienda (con su descuento), el estacionamiento y la bodega (cada uno con el suyo),
    el valor total de compraventa, y luego subsidio, ahorro, pie y crédito. Lo que resta lleva «−» y los pesos van exactos (la nota al pie los llama equivalencias aproximadas)."""
    m, ufv = cot["montos"], (cot.get("uf") or {}).get("valor")

    def fila(rotulo: str, valor: Optional[float], destacada: bool = False, signo: str = "") -> Optional[Dict[str, Any]]:
        if valor is None:
            return None
        pesos = clp_exacto(valor, ufv)
        return {"rotulo": rotulo, "uf": signo + fmt_uf(valor), "pesos": signo + fmt_clp(pesos) if pesos is not None else None, "destacada": destacada}
    estac = bool(m.get("con_estacionamiento") and m.get("estacionamiento_uf"))          # las cotizaciones guardadas antes de estos cambios no traen las claves: salen como siempre
    bodega = bool(m.get("con_bodega") and m.get("bodega_uf"))
    filas = [fila("Valor de la vivienda", m["valor_uf"])]
    if m.get("descuento_uf"):
        filas += [fila(rotulo_descuento(m), m["descuento_uf"], signo="–"), fila("Valor con descuento", m.get("valor_con_descuento_uf"), destacada=True)]
    for va, nombre, clave, prefijo in ((estac, "Estacionamiento", "estacionamiento_uf", "estacionamiento_"), (bodega, "Bodega", "bodega_uf", "bodega_")):
        if va:
            filas.append(fila(nombre, m[clave]))
            if m.get(f"{prefijo}descuento_uf"):
                filas.append(fila(rotulo_descuento(m, prefijo), m[f"{prefijo}descuento_uf"], signo="–"))
    if estac or bodega or m.get("descuento_uf"):
        filas.append(fila("Valor total de compraventa", m.get("valor_final_uf"), destacada=True))
    filas += [fila("Subsidio", m["subsidio_uf"], signo="–"), fila("Ahorro del cliente", m["ahorro_uf"], signo="–"), fila("Pie (ahorro + subsidio)", m["pie_uf"], destacada=True),
              fila("Crédito hipotecario estimado", m["credito_uf"], destacada=True)]
    return [f for f in filas if f]


def otros_costos(cot: Dict[str, Any]) -> List[Dict[str, str]]:
    m = cot["montos"]
    filas: List[Dict[str, str]] = []
    if m.get("reserva_clp") or m.get("reserva_uf"):
        filas.append({"rotulo": "Reserva", "valor": fmt_clp(m["reserva_clp"]) if m.get("reserva_clp") else fmt_uf(m["reserva_uf"])})
    if m.get("estacionamiento_uf") and not m.get("con_estacionamiento"):             # si ya va en el resumen, no se repite aquí
        filas.append({"rotulo": "Estacionamiento" + (" (obligatorio)" if m.get("estacionamiento_obligatorio") else " (opcional)"), "valor": fmt_uf(m["estacionamiento_uf"])})
    if m.get("bodega_uf") and not m.get("con_bodega"):
        filas.append({"rotulo": "Bodega (opcional)", "valor": fmt_uf(m["bodega_uf"])})
    return filas


def asunto(cot: Dict[str, Any]) -> str:
    return _limpio(f"Cotización {cot['proyecto']['nombre']} – {cot['tipologia']['nombre']}", ASUNTO_MAX)


def _entrega_corta(entrega: Optional[str]) -> Optional[str]:
    """«Entrega junio 2027» → «Junio 2027» (en la fila que ya se llama «Entrega»)."""
    if not entrega:
        return None
    t = re.sub(r"^Entrega\s+", "", entrega).strip()
    return t[:1].upper() + t[1:] if t else None


def _linea_vivienda(cot: Dict[str, Any]) -> str:
    t = cot["tipologia"]
    return t["nombre"] + (f" ({t['detalle']})" if t.get("detalle") else "")


# ── Correo ────────────────────────────────────────────────────────────────────

URL_LOGO = "https://quesubsidio.cl/img/logo-horizontal.png"
_C_AZUL, _C_GRIS, _C_TENUE, _C_LINEA, _C_ENLACE, _C_OK = "#1e3a5f", "#6b7686", "#eaf2fb", "#dbe3ee", "#1d63c4", "#1f7a4d"
CODEUDOR_CORREO = "Si complementas renta, solicita a tu codeudor los antecedentes de su perfil."
CODEUDOR_PDF = "Si complementas renta, tu codeudor deberá presentar sus antecedentes personales y laborales según su propio perfil."
CANAL_SEGURO = "Envía los documentos por el canal seguro que te indique tu ejecutiva."


def _h(t: Any) -> str:
    return _xml(str(t), {'"': "&quot;"})


def _grupos_documentos(d: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Los grupos de la lista de documentos. Una cotización guardada antes del cambio trae solo ``lista``: sale como un solo grupo."""
    if d.get("grupos"):
        return d["grupos"]
    return [{"titulo": None, "items": [{"texto": x, "recibido": False, "enlace": None, "opcional": False} for x in d.get("lista") or []]}]


def _html_documentos(cot: Dict[str, Any]) -> str:
    d = cot.get("documentos")
    if not d:
        return ""
    perfil = f'<p style="font-size:13px;color:{_C_GRIS};margin:2px 0 10px;">Perfil: {_h(d["perfil"])}</p>' if d.get("perfil") else ""
    bloques = []
    for n, g in enumerate(_grupos_documentos(d), 1):
        filas = ""
        for x in g["items"]:
            casilla = (f'<span style="display:inline-block;width:14px;height:14px;line-height:14px;text-align:center;background:{_C_OK};color:#fff;border-radius:3px;font-size:11px;">&#10003;</span>' if x["recibido"]
                       else f'<span style="display:inline-block;width:12px;height:12px;border:1.5px solid #9fb3cc;border-radius:3px;"></span>')
            lado = (f'<span style="color:{_C_OK};font-size:12px;font-weight:bold;">Recibido</span>' if x["recibido"]
                    else (f'<a href="{_h(x["enlace"])}" style="color:{_C_ENLACE};font-size:12px;font-weight:bold;text-decoration:none;">Obtener certificado</a>' if x.get("enlace") else ""))
            filas += (f'<tr><td width="26" valign="top" style="padding:5px 0;">{casilla}</td><td style="padding:5px 8px 5px 0;font-size:14px;color:{"#7a8594" if x["recibido"] else _C_AZUL};">{_h(x["texto"])}</td>'
                      f'<td align="right" valign="top" style="padding:5px 0;white-space:nowrap;">{lado}</td></tr>')
        titulo = f'<h3 style="color:{_C_ENLACE};font-size:15px;margin:16px 0 4px;">{n:02d}&nbsp; {_h(g["titulo"])}</h3>' if g.get("titulo") else ""
        bloques.append(titulo + f'<table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">{filas}</table>')
    todo = '<p style="font-size:14px;color:%s;font-weight:bold;margin:12px 0 0;">¡Ya recibimos todos tus documentos obligatorios! Gracias.</p>' % _C_OK if not d.get("lista") else ""
    return (f'<h2 style="color:{_C_AZUL};font-size:20px;margin:26px 0 0;">Documentos para tu evaluación hipotecaria</h2>{perfil}{"".join(bloques)}{todo}'
            f'<p style="font-size:13px;color:{_C_AZUL};margin:14px 0 4px;">{_h(CODEUDOR_CORREO)}</p><p style="font-size:13px;color:{_C_AZUL};margin:0;">{_h(CANAL_SEGURO)}</p>')


def html_correo(cot: Dict[str, Any]) -> str:
    """El correo al cliente (todo dato que viene de fuera se escapa). El detalle completo va en el PDF adjunto."""
    e, p, c, tip = cot["ejecutivo"], cot["proyecto"], cot["cliente"], cot["tipologia"]
    filas = "".join(
        f'<tr style="{"background:%s;" % _C_TENUE if f["destacada"] else ""}"><td style="padding:10px 14px;font-size:15px;color:{_C_AZUL};{"font-weight:bold;" if f["destacada"] else ""}">{_h(f["rotulo"])}</td>'
        f'<td align="right" style="padding:10px 8px;font-size:15px;font-weight:bold;color:{_C_AZUL};white-space:nowrap;">{_h(f["uf"])}</td>'
        f'<td align="right" style="padding:10px 14px;font-size:13px;color:{_C_GRIS};white-space:nowrap;">{_h(f["pesos"]) if f["pesos"] else ""}</td></tr>'
        for f in filas_resumen(cot))
    ufv = cot.get("uf") or {}
    nota_uf = (f'<p style="font-size:11px;color:{_C_GRIS};margin:8px 0 0;">UF referencial del {_h(fmt_fecha_corta(ufv.get("fecha")) or "día")}: {_h(fmt_clp(ufv["valor"]))} · Equivalencias aproximadas.</p>' if ufv.get("valor") else "")
    nota_oferta = f'<p style="font-size:11px;color:{_C_GRIS};margin:4px 0 0;">{_h(cot["nota_oferta"])}</p>' if cot.get("nota_oferta") else ""
    otros = "".join((f'<p style="font-size:14px;color:{_C_AZUL};margin:2px 0;"><b>Reserva: {_h(o["valor"])}</b></p>' if o["rotulo"] == "Reserva"
                     else f'<p style="font-size:14px;color:{_C_AZUL};margin:2px 0;">{_h(o["rotulo"])}: <b>{_h(o["valor"])}</b></p>') for o in otros_costos(cot))
    avisos = "".join(f"<li>{_h(a)}</li>" for a in cot["avisos"])
    contacto = " · ".join(x for x in (e.get("nombre"), fmt_celular(e.get("celular")) if e.get("celular") else None, e.get("correo")) if x)
    ejecutiva = (f'<h3 style="color:{_C_AZUL};font-size:15px;margin:22px 0 4px;">Tu ejecutiva</h3><p style="font-size:14px;color:{_C_AZUL};margin:0;">{_h(contacto)}</p>' if contacto else "")
    return f"""
    <div style="font-family:Arial,Helvetica,sans-serif;max-width:640px;margin:auto;color:{_C_AZUL};">
      <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;"><tr>
        <td valign="middle"><h1 style="font-size:26px;line-height:1.2;margin:0;color:{_C_AZUL};">Cotización de tu vivienda</h1>
          <p style="font-size:13px;color:{_C_GRIS};margin:4px 0 0;">{_h(p["nombre"])} · {_h(tip.get("etiqueta") or tip["nombre"])}</p></td>
        <td align="right" valign="middle" width="170"><img src="{URL_LOGO}" alt="QuéSubsidio" width="160" style="display:block;border:0;"></td></tr></table>
      <hr style="border:0;border-top:1px solid {_C_LINEA};margin:14px 0 16px;">
      <h2 style="font-size:18px;margin:0 0 4px;color:{_C_AZUL};">Hola {_h(c.get("primer_nombre") or c["nombre"])},</h2>
      <p style="font-size:14px;margin:0 0 14px;">Te enviamos tu cotización. El detalle completo va en el PDF adjunto.</p>
      <table width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;">{filas}</table>
      {nota_uf}{nota_oferta}
      <div style="margin-top:10px;">{otros}</div>
      {f'<ul style="font-size:12px;color:#8a5a00;margin:12px 0 0;padding-left:18px;">{avisos}</ul>' if avisos else ''}
      {_html_documentos(cot)}
      {ejecutiva}
      <hr style="border:0;border-top:1px solid {_C_LINEA};margin:22px 0 10px;">
      <p style="font-size:11px;color:{_C_GRIS};margin:0;">{_h(DESCARGO_CORREO)}</p>
      <p style="font-size:11px;color:{_C_GRIS};margin:4px 0 0;">QuéSubsidio · quesubsidio.cl</p>
    </div>"""


# ── WhatsApp ──────────────────────────────────────────────────────────────────

def texto_whatsapp(cot: Dict[str, Any]) -> str:
    """Texto que acompaña al PDF en WhatsApp (el máximo de WhatsApp para el pie de un documento es 1024 caracteres)."""
    m, e = cot["montos"], cot["ejecutivo"]
    quien = f"Soy {e['nombre']}" if e.get("nombre") else "Te escribo"
    lineas = [f"Hola {cot['cliente']['nombre']} 👋 {quien}. Te envío la cotización de {_linea_vivienda(cot)} en {cot['proyecto']['nombre']}.", "",
              f"• Valor: {fmt_uf(m['valor_uf'])}"]
    if m.get("descuento_uf"):
        lineas += [f"• {rotulo_descuento(m)}: – {fmt_uf(m['descuento_uf'])}", f"• Valor con descuento: {fmt_uf(m['valor_con_descuento_uf'])}"]
    estac, bodega = bool(m.get("con_estacionamiento") and m.get("estacionamiento_uf")), bool(m.get("con_bodega") and m.get("bodega_uf"))
    for va, nombre, clave, prefijo in ((estac, "Estacionamiento", "estacionamiento_uf", "estacionamiento_"), (bodega, "Bodega", "bodega_uf", "bodega_")):
        if va:
            lineas.append(f"• {nombre}: + {fmt_uf(m[clave])}")
            if m.get(f"{prefijo}descuento_uf"):
                lineas.append(f"• {rotulo_descuento(m, prefijo)}: – {fmt_uf(m[f'{prefijo}descuento_uf'])}")
    if estac or bodega:
        lineas.append(f"• Valor total de compraventa: {fmt_uf(m['valor_final_uf'])}")
    if m.get("subsidio_uf") is not None:
        lineas.append(f"• Subsidio: {fmt_uf(m['subsidio_uf'])}")
    if m.get("ahorro_uf") is not None:
        lineas.append(f"• Tu ahorro: {fmt_uf(m['ahorro_uf'])}")
    if m.get("pie_uf") is not None:
        lineas.append(f"• Pie (ahorro + subsidio): {fmt_uf(m['pie_uf'])}")
    if m.get("credito_uf") is not None:
        lineas.append(f"• Crédito estimado: {fmt_uf(m['credito_uf'])}")
    desde = hasta = len(lineas)                                   # qué líneas son la lista de documentos
    if cot.get("documentos"):
        d = cot["documentos"]
        lineas += ["", "Para tu evaluación necesitamos:" if d["lista"] else "¡Ya recibimos todos los documentos que necesitamos! Gracias."] + [f"• {x}" for x in d["lista"]]
        if d["lista"] and d.get("recibidos"):
            lineas.append("Ya recibimos: " + ", ".join(d["recibidos"]) + ".")
        hasta = len(lineas)
    if cot.get("nota_oferta"):
        lineas += ["", cot["nota_oferta"]]
    lineas += ["", "Valores referenciales, sujetos a evaluación del banco y a disponibilidad. Cualquier duda, escríbeme por aquí."]
    texto = "\n".join(lineas)
    if len(texto) > MAX_CAPTION_WHATSAPP and hasta > desde:       # no cabe en el mensaje: la lista completa va en el PDF que se envía con él (nunca cortada a la mitad)
        lineas[desde:hasta] = ["", "Los documentos para tu evaluación están en la página 2 del PDF adjunto."]
        texto = "\n".join(lineas)
    return texto if len(texto) <= MAX_CAPTION_WHATSAPP else texto[:MAX_CAPTION_WHATSAPP - 1].rstrip() + "…"


# ── PDF ───────────────────────────────────────────────────────────────────────

LOGO_PDF = Path(__file__).resolve().parents[2] / "frontend" / "img" / "logo-horizontal.png"


def _logo_pdf(ancho: float):
    """El logo de QueSubsidio para la cabecera del PDF, o ``None`` si el archivo no está (el PDF sale igual, sin logo)."""
    try:
        from PIL import Image as _Imagen
        from reportlab.platypus import Image
        with _Imagen.open(LOGO_PDF) as im:
            w, h = im.size
        logo = Image(str(LOGO_PDF), width=ancho, height=ancho * h / w)
        logo.hAlign = "LEFT"
        return logo
    except Exception:
        return None


def generar_pdf(cot: Dict[str, Any], _nivel: int = 0) -> bytes:
    """El PDF para el cliente. Página 1: su cotización (saludo, la vivienda, el resumen financiero, la reserva y su ejecutiva). Página 2 (si se eligió el tipo de cliente): los documentos que necesita, con
    casilla para marcar y el enlace para obtener cada certificado. Si con tanto contenido la primera no cabe en una hoja, se vuelve a armar más compacto (hasta dos veces). Solo depende del diccionario de
    ``armar``: sirve igual con la «foto» guardada."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Flowable, HRFlowable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    azul, gris, tenue, linea = colors.HexColor(_C_AZUL), colors.HexColor(_C_GRIS), colors.HexColor(_C_TENUE), colors.HexColor(_C_LINEA)
    enlace, verde, gris_caja = colors.HexColor(_C_ENLACE), colors.HexColor(_C_OK), colors.HexColor("#f1f3f6")
    docs, m, c, p, e, tip = cot.get("documentos"), cot["montos"], cot["cliente"], cot["proyecto"], cot["ejecutivo"], cot["tipologia"]
    relleno = (6, 4.5, 3.5)[min(_nivel, 2)]
    tam, interlineado = (10, 13.5) if _nivel < 2 else (9, 12)
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=tam, leading=interlineado, textColor=azul)
    chico = ParagraphStyle("chico", parent=base, fontSize=8, leading=10.5, textColor=gris)
    titulo = ParagraphStyle("titulo", parent=base, fontName="Helvetica-Bold", fontSize=23, leading=27)
    subt = ParagraphStyle("subt", parent=base, fontSize=10.5, leading=13, textColor=gris)
    saludo = ParagraphStyle("saludo", parent=base, fontName="Helvetica-Bold", fontSize=15, leading=19, spaceAfter=3)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=15, leading=19, spaceBefore=10 if _nivel < 2 else 6, spaceAfter=4)
    h3 = ParagraphStyle("h3", parent=base, fontName="Helvetica-Bold", fontSize=11, leading=14, textColor=enlace, spaceBefore=8, spaceAfter=3)
    negrita = ParagraphStyle("negrita", parent=base, fontName="Helvetica-Bold")
    der = ParagraphStyle("der", parent=base, alignment=TA_RIGHT)
    der_neg = ParagraphStyle("der_neg", parent=der, fontName="Helvetica-Bold")
    der_gris = ParagraphStyle("der_gris", parent=der, fontSize=9, textColor=gris)
    enlace_st = ParagraphStyle("enlace_st", parent=der, fontSize=8.5, leading=11)

    def P(texto: Any, estilo=base) -> Paragraph:
        return Paragraph(_xml(_latin(str(texto))), estilo)

    class Casilla(Flowable):
        """Casilla para marcar (con tilde verde si el cliente ya entregó ese documento)."""
        def __init__(self, marcada: bool = False, lado: float = 10.5):
            super().__init__()
            self.marcada, self.width, self.height = marcada, lado, lado

        def draw(self):
            lado, cv = self.width, self.canv
            cv.setLineWidth(0.9)
            if self.marcada:
                cv.setFillColor(verde); cv.setStrokeColor(verde)
                cv.roundRect(0, 0, lado, lado, 2.2, stroke=1, fill=1)
                cv.setStrokeColor(colors.white); cv.setLineWidth(1.4)
                ruta = cv.beginPath(); ruta.moveTo(lado * 0.22, lado * 0.5); ruta.lineTo(lado * 0.42, lado * 0.27); ruta.lineTo(lado * 0.78, lado * 0.74)
                cv.drawPath(ruta, stroke=1, fill=0)
            else:
                cv.setStrokeColor(colors.HexColor("#9fb3cc"))
                cv.roundRect(0, 0, lado, lado, 2.2, stroke=1, fill=0)

    def tarjeta(filas: List[List[Any]], anchos: List[float], fondo, relleno_v: float = 7, relleno_h: float = 12) -> Table:
        t_ = Table(filas, colWidths=anchos)
        t_.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), fondo), ("ROUNDEDCORNERS", [8, 8, 8, 8]), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                ("TOPPADDING", (0, 0), (-1, -1), relleno_v), ("BOTTOMPADDING", (0, 0), (-1, -1), relleno_v), ("LEFTPADDING", (0, 0), (-1, -1), relleno_h), ("RIGHTPADDING", (0, 0), (-1, -1), relleno_h)]))
        return t_

    ancho = A4[0] - 36 * mm - 12                      # el ancho útil del marco (descontado su margen interno): así tablas y párrafos quedan alineados
    logo = _logo_pdf(42 * mm)

    def cabecera(titulo_txt: str, subtitulo: str) -> List[Any]:
        if logo is not None:
            logo.hAlign = "RIGHT"
            cab = Table([[P(titulo_txt, titulo), logo], [P(subtitulo, subt), ""]], colWidths=[ancho * 0.66, ancho * 0.34])
            cab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, 0), "MIDDLE"), ("VALIGN", (0, 1), (-1, 1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("SPAN", (1, 0), (1, 1))]))
        else:
            cab = Table([[P(titulo_txt, titulo)], [P(subtitulo, subt)]], colWidths=[ancho])
            cab.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0)]))
        return [cab, HRFlowable(width="100%", thickness=0.7, color=linea, spaceBefore=7, spaceAfter=10)]

    def ejecutiva() -> List[Any]:
        contacto = [x for x in (e.get("nombre"), fmt_celular(e.get("celular")) if e.get("celular") else None, e.get("correo")) if x]
        if not contacto:
            return []
        return [Spacer(1, 6), P("Tu ejecutiva", ParagraphStyle("ej", parent=negrita, fontSize=11, spaceAfter=2)), P(" · ".join(contacto))]

    etiqueta = tip.get("etiqueta") or tip["nombre"]
    ufv = (cot.get("uf") or {}).get("valor")
    historia: List[Any] = cabecera("Cotización de tu vivienda", f"{p['nombre']} · {etiqueta} · Emitida el {fecha_larga(cot['emitida'])}")
    historia += [P(f"Hola {c.get('primer_nombre') or c['nombre']},", saludo),
                 P("Conoce el detalle de tu vivienda y los próximos pasos para financiarla." if docs else "Conoce el detalle de tu vivienda.")]

    # La vivienda en una tarjeta
    lineas_card = [Paragraph(_xml(_latin(p["nombre"])), ParagraphStyle("pn", parent=negrita, fontSize=13, leading=17, spaceAfter=3))]
    partes = [x for x in (f"Inmobiliaria {p['inmobiliaria']}" if p.get("inmobiliaria") else None, p.get("entrega"), f"Vivienda {p['condicion'].lower()}" if p.get("condicion") else None) if x]
    for texto in (" · ".join(partes), tip.get("detalle"), p.get("ubicacion")):
        if texto:
            lineas_card.append(P(texto, ParagraphStyle("pl", parent=base, spaceAfter=2)))
    arriendo = cot.get("renta")                       # las cotizaciones guardadas antes de este cambio no traen la clave
    if arriendo:
        rentabilidad = f" · rentabilidad bruta anual {arriendo['rentabilidad']}" if arriendo.get("rentabilidad") else ""
        lineas_card += [P(f"Arriendo actual: {arriendo['arriendo']} al mes{rentabilidad}", ParagraphStyle("pa", parent=base, spaceAfter=1)), P(arriendo["nota"] + ".", chico)]
    historia += [Spacer(1, 8), tarjeta([[lineas_card]], [ancho], tenue, 9, 14)]

    # Resumen financiero
    historia.append(P("Resumen financiero", h2))
    filas_fin, estilos = [], [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), relleno), ("BOTTOMPADDING", (0, 0), (-1, -1), relleno), ("LEFTPADDING", (0, 0), (-1, -1), 14), ("RIGHTPADDING", (0, 0), (-1, -1), 14)]
    for n, f in enumerate(filas_resumen(cot)):
        filas_fin.append([P(f["rotulo"], negrita if f["destacada"] else base), P(f["uf"], der_neg), P(f["pesos"] or "", der_gris)])
        if f["destacada"]:
            estilos += [("BACKGROUND", (0, n), (-1, n), tenue), ("ROUNDEDCORNERS", [6, 6, 6, 6])] if False else [("BACKGROUND", (0, n), (-1, n), tenue)]
    tabla = Table(filas_fin, colWidths=[ancho * 0.5, ancho * 0.22, ancho * 0.28])
    tabla.setStyle(TableStyle(estilos))
    historia.append(tabla)
    notas: List[Any] = []
    if ufv:
        fecha_uf = fmt_fecha_corta((cot.get("uf") or {}).get("fecha"))
        notas.append(P(f"UF referencial del {fecha_uf or 'día'}: {fmt_clp(ufv)} · Equivalencias aproximadas.", chico))
    if cot.get("nota_oferta"):
        notas.append(P(cot["nota_oferta"], chico))
    historia += [Spacer(1, 4)] + notas

    # Reserva y otros costos informados
    otros = otros_costos(cot)
    if otros:
        historia += [Spacer(1, 8), tarjeta([[P(o["rotulo"], negrita), P(o["valor"], der_neg)] for o in otros], [ancho * 0.6, ancho * 0.4], gris_caja, 5 if _nivel else 7)]
    if cot["avisos"]:
        historia += [P("A tener en cuenta", h3)] + [P(f"• {a}", ParagraphStyle("aviso", parent=chico, textColor=colors.HexColor("#8a5a00"), leftIndent=4)) for a in cot["avisos"]]
    if docs:
        historia += [P("Tu próximo paso", h2), P("Reúne los documentos de la página siguiente para iniciar tu evaluación.")]
    historia += ejecutiva() + [Spacer(1, 8 if _nivel < 2 else 4), P(DESCARGO, chico)]

    # Página 2: los documentos
    if docs:
        historia += [PageBreak()] + cabecera("Avancemos con tu vivienda", f"{p['nombre']} · Documentación para evaluación bancaria")
        historia += [P("Para continuar, necesitamos los siguientes antecedentes del solicitante."), P("Documentos para tu evaluación hipotecaria", h2)]
        if docs.get("perfil"):
            historia.append(P(f"Perfil: {docs['perfil']}", subt))
        for n, g in enumerate(_grupos_documentos(docs), 1):
            if g.get("titulo"):
                historia.append(P(f"{n:02d}   {g['titulo']}", h3))
            filas_doc = []
            for x in g["items"]:
                texto = Paragraph(_xml(_latin(x["texto"])) + (f' <font color="{_C_OK}" size="8"><b>· Recibido</b></font>' if x["recibido"] else ""), ParagraphStyle("it", parent=base, textColor=gris if x["recibido"] else azul))
                url = Paragraph(f'<a href="{_xml(x["enlace"], {chr(34): "&quot;"})}" color="{_C_ENLACE}"><b>Obtener certificado</b></a>', enlace_st) if x.get("enlace") else ""
                filas_doc.append([Casilla(x["recibido"]), texto, url])
            if filas_doc:
                lista = Table(filas_doc, colWidths=[8 * mm, ancho - 8 * mm - 34 * mm, 34 * mm])
                lista.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3), ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
                historia.append(lista)
        if not docs.get("lista"):
            historia.append(P("¡Ya recibimos todos tus documentos obligatorios! Gracias.", ParagraphStyle("ok", parent=negrita, textColor=verde, spaceBefore=6)))
        historia += [Spacer(1, 8), P(CODEUDOR_PDF), Spacer(1, 12),
                     tarjeta([[[P("¿Qué sigue?", ParagraphStyle("qs", parent=negrita, fontSize=12, leading=15, spaceAfter=3)), P("Envía tus antecedentes por el canal seguro que te indique tu ejecutiva.", ParagraphStyle("q1", parent=base, spaceAfter=2)),
                                P("Revisaremos tus opciones de subsidio y financiamiento hipotecario.")]]], [ancho], tenue, 10, 14)]
        historia += ejecutiva()

    def pie(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(gris)
        canvas.drawString(18 * mm, 10 * mm, "QuéSubsidio · quesubsidio.cl")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, str(doc.page))
        canvas.restoreState()

    buf = io.BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm, title=_latin(asunto(cot)), author="QueSubsidio", subject="Cotización referencial de vivienda")
    pdf.build(historia, onFirstPage=pie, onLaterPages=pie)
    if pdf.page > (2 if docs else 1) and _nivel < 2:
        return generar_pdf(cot, _nivel + 1)
    return buf.getvalue()
