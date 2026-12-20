"""Reglas de documentos: qué documentos se piden según la calificación del cliente, cómo se clasifica un archivo
recibido y qué falta por entregar.

Movido sin cambios desde main.py (Fase 6, tramo 2, lote A). Funciones puras, sin red ni estado.
``_CAMPOS_CALIFICACION`` (las preguntas de calificación) vive aquí porque de ellas depende qué documentos se piden;
también lo usan el bot y las rutas.
"""
import re
import unicodedata
from datetime import date, datetime
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo


# Campos de calificación que viven en columnas boolean propias (no en el blob datos)
_CAMPOS_CALIFICACION = [
    "tiene_rsh", "tiene_propiedad", "subsidio_previo",
    "ahorro_ok", "trabajo_indefinido", "complemento_renta",
]


# ── Qué documentos se piden ───────────────────────────────────────────────────────────────────────────
# UNA sola lista por tipo de cliente (pedido del dueño, 2026-12-20: «el bot y la evaluación siempre solicitan lo mismo para cada tipo de cliente»). La usan «Cotizar» (correo, WhatsApp y PDF), el bot,
# el aviso de documentos recibidos y el panel de interesados. Para cambiar un documento se cambia solo aquí.
# Páginas oficiales donde la persona obtiene el certificado (el enlace «Obtener certificado» de la lista).
ENLACE_RSH = "https://www.chileatiende.gob.cl/fichas/42344-registro-social-de-hogares-rsh-y-cartola-hogar"
ENLACE_CMF = "https://www.chileatiende.gob.cl/fichas/2614-informe-de-deudas-del-sistema-financiero"
ENLACE_CARPETA = "https://www.chileatiende.gob.cl/fichas/3262-carpeta-tributaria-electronica"
# Cada documento: (tipo con que se guarda en el CRM —para saber si ya lo entregó—, texto que lee el cliente, enlace para obtenerlo, opcional). Los «si tienes» son opcionales: no se dan por
# entregados ni cuentan como faltantes.
_PERSONALES = [("carnet_identidad", "Cédula de identidad por ambos lados.", None, False),
               ("certificado_rsh", "Cartola actualizada del Registro Social de Hogares.", ENLACE_RSH, False),
               ("informe_deudas", "Informe de deudas CMF.", ENLACE_CMF, False),
               (None, "Título profesional o técnico, si tienes (BancoEstado).", None, True),
               (None, "Certificado de Anotaciones Vigentes, si tienes vehículo.", None, True)]
_LIQUIDACIONES = ("liquidacion_sueldo", "Últimas 6 liquidaciones de sueldo.", None, False)
_AFP = ("certificado_afp", "Certificado AFP de las últimas 12 cotizaciones (con RUT del empleador).", None, False)
_ANTIGUEDAD = ("antiguedad_laboral", "Certificado de antigüedad laboral emitido por la empresa.", None, False)
# Trabajador independiente: lista entregada por el dueño (2026-12-20). No lleva liquidaciones ni certificado AFP. ``{f29}`` se reemplaza por el mes de dos meses atrás (el último F29 que con seguridad ya
# está declarado): en diciembre dice «octubre», como lo pidió, y avanza solo cada mes.
_INDEPENDIENTE = [("carpeta_tributaria_sii", "Carpeta tributaria para créditos del SII (que aparezca el F29 de {f29}).", ENLACE_CARPETA, False),
                  ("carpeta_tributaria_personal", "Carpeta tributaria del titular como persona natural.", None, False),
                  ("declaracion_anual_impuestos", "Últimas 2 declaraciones anuales de impuesto a la renta (F22).", None, False),
                  ("formulario_29", "Formularios 29 (IVA/PPM) de los últimos 12 meses.", None, False),
                  ("pago_f29", "Comprobantes de pago de impuestos (F29) de los últimos 6 meses.", None, False),
                  ("inicio_actividades", "Inicio de actividades en el SII.", None, False),
                  ("aceptacion_declaraciones", "Aceptación de la declaración anual de impuestos de los últimos 2 años.", None, False)]
# tipo de cliente → (nombre en la lista, perfil que lee el cliente, grupos de documentos)
DOCUMENTOS_POR_TIPO: Dict[str, Tuple[str, str, List[Tuple[str, List[tuple]]]]] = {
    "dependiente": ("Dependiente", "Trabajador dependiente", [("Antecedentes personales", _PERSONALES), ("Antecedentes laborales", [_LIQUIDACIONES, _AFP, _ANTIGUEDAD])]),
    "independiente": ("Independiente", "Trabajador independiente", [("Antecedentes personales", _PERSONALES), ("Antecedentes laborales", _INDEPENDIENTE)]),
    "fuerza_armada": ("Fuerzas Armadas", "Fuerzas Armadas", [("Antecedentes personales", _PERSONALES), ("Antecedentes laborales", [_LIQUIDACIONES])]),
}
TIPO_POR_DEFECTO = "dependiente"
# Lo que dijo el cliente en el chat (``tipo_trabajo``) → tipo de cliente
_TIPO_POR_TRABAJO = {"independiente": "independiente", "dueño_empresa": "independiente", "fuerza_armada": "fuerza_armada",
                     "dependiente_indefinido": "dependiente", "dependiente_plazo_fijo": "dependiente"}
_MESES_LARGOS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]

# Nombre corto y cuántos archivos son (lo que se dice al confirmar un documento y al contar los que faltan)
_NOMBRE_Y_CANTIDAD: Dict[str, Tuple[str, int]] = {
    "carnet_identidad":            ("Cédula de identidad", 2),
    "certificado_rsh":             ("Certificado RSH", 1),
    "informe_deudas":              ("Informe de deudas CMF", 1),
    "liquidacion_sueldo":          ("Liquidaciones de sueldo", 6),
    "certificado_afp":             ("Certificado de AFP", 1),
    "antiguedad_laboral":          ("Certificado de antigüedad", 1),
    "carpeta_tributaria_sii":      ("Carpeta tributaria para créditos del SII", 1),
    "carpeta_tributaria_personal": ("Carpeta tributaria de persona natural", 1),
    "declaracion_anual_impuestos": ("Declaraciones anuales de impuesto (F22)", 1),
    "formulario_29":               ("Formularios 29 de los últimos 12 meses", 1),
    "pago_f29":                    ("Pagos de F29 de los últimos 6 meses", 1),
    "inicio_actividades":          ("Inicio de actividades en el SII", 1),
    "aceptacion_declaraciones":    ("Aceptación de las declaraciones anuales", 1),
}

# Se suman a la lista de cualquier tipo de cliente según lo que cuente: (tipo, config, condición)
_DOCS_COMPLEMENTARIOS: List[tuple] = [
    ("cartola_ahorro",               {"label": "Cartola de ahorro",                "cantidad": 1}, lambda d: d.get("ahorro_ok") is True),
    ("cedula_complementador",        {"label": "Cédula del complementador",        "cantidad": 2}, lambda d: d.get("complemento_renta") is True),
    ("liquidaciones_complementador", {"label": "Liquidaciones del complementador", "cantidad": 6}, lambda d: d.get("complemento_renta") is True),
    ("certificado_afp_complementador",    {"label": "Certificado de AFP del complementador",        "cantidad": 1}, lambda d: d.get("complemento_renta") is True),
    ("antiguedad_laboral_complementador", {"label": "Certificado de antigüedad del complementador", "cantidad": 1}, lambda d: d.get("complemento_renta") is True),
    ("informe_deudas_complementador",     {"label": "Informe de deudas CMF del complementador",     "cantidad": 1}, lambda d: d.get("complemento_renta") is True),
]


def mes_f29(hoy: date) -> str:
    """El nombre del mes de dos meses atrás."""
    return _MESES_LARGOS[(hoy.month - 3) % 12]


def _hoy() -> date:
    return datetime.now(ZoneInfo("America/Santiago")).date()


def tipo_conocido(datos: Optional[Dict]) -> Optional[str]:
    """El tipo de cliente que se SABE (``None`` si no se sabe). Manda lo que haya elegido una persona del equipo (``tipo_cliente``); si no, lo que dijo el cliente en el chat (``tipo_trabajo``). Un cliente tiene un solo tipo."""
    d = datos or {}
    if d.get("tipo_cliente") in DOCUMENTOS_POR_TIPO:
        return d["tipo_cliente"]
    return _TIPO_POR_TRABAJO.get(d.get("tipo_trabajo") or "")


def tipo_de_cliente(datos: Optional[Dict]) -> str:
    """``dependiente`` | ``independiente`` | ``fuerza_armada``: el que se sabe (``tipo_conocido``) o, si no se sabe, dependiente."""
    return tipo_conocido(datos) or TIPO_POR_DEFECTO


def datos_de_documentos(prospecto: Optional[Dict]) -> Dict:
    """Lo que decide qué documentos se piden: las respuestas de calificación (columnas del prospecto) y el tipo de cliente (del blob ``datos``). Los llamadores usan esto en vez de armarlo a mano."""
    p = prospecto or {}
    datos = {campo: p.get(campo) for campo in _CAMPOS_CALIFICACION}
    blob = p.get("datos") if isinstance(p.get("datos"), dict) else {}
    datos["tipo_cliente"] = blob.get("tipo_cliente")
    datos["tipo_trabajo"] = blob.get("tipo_trabajo")
    return datos


def textos_documentos(tipo: str, hoy: Optional[date] = None) -> List[str]:
    """Todos los documentos de ese tipo de cliente, sin el punto final (para la lista de la ventana de «Cotizar»)."""
    f29 = mes_f29(hoy or _hoy())
    return [texto.replace("{f29}", f29).rstrip(".") for _, items in DOCUMENTOS_POR_TIPO[tipo][2] for _, texto, _, _ in items]


def _docs_requeridos(datos: Dict, hoy: Optional[date] = None) -> Dict[str, Dict]:
    """Los documentos que se le piden a este cliente: ``{tipo: {label, cantidad, texto}}``. Los de su tipo de cliente (la misma lista de «Cotizar», sin los «si tienes»), más la cartola de ahorro si dijo
    tener ahorro y los del complementador si complementa renta. El RSH no se pide a quien dijo que no lo tiene (el bot le explica cómo tramitarlo)."""
    datos = datos or {}
    f29 = mes_f29(hoy or _hoy())
    resultado: Dict[str, Dict] = {}
    for _, items in DOCUMENTOS_POR_TIPO[tipo_de_cliente(datos)][2]:
        for tipo, texto, _, opcional in items:
            if opcional or not tipo or (tipo == "certificado_rsh" and datos.get("tiene_rsh") is False):
                continue
            label, cantidad = _NOMBRE_Y_CANTIDAD[tipo]
            resultado[tipo] = {"label": label, "cantidad": cantidad, "texto": texto.replace("{f29}", f29).rstrip(".")}
    for tipo, cfg, condicion in _DOCS_COMPLEMENTARIOS:
        if condicion(datos):
            resultado[tipo] = {**cfg, "texto": cfg["label"] + (f" ({cfg['cantidad']} archivos)" if cfg["cantidad"] > 1 else "")}
    return resultado


# Palabras clave para clasificar documentos por nombre de archivo. Regla del dueño (2026-12-17): si el nombre no dice claramente qué es, el documento queda «otro» (se ve como «Sin clasificar»
# en el CRM y alguien lo clasifica), en vez de adivinar: un tipo equivocado cuenta como entregado un documento que no lo está.
_KEYWORDS_TIPO: List[tuple] = [
    ("inicio_actividades", ["inicio_de_actividades", "inicio_actividades", "iniciacion_de_actividades"]),            # los de independientes: solo si el nombre lo dice sin dudas (un «F29» o una «carpeta tributaria»
    ("aceptacion_declaraciones", ["aceptacion_de_la_declaracion", "aceptacion_declaracion", "aceptacion_de_declaracion"]),   # pueden ser de varios tipos: quedan «otro» y los clasifica una persona)
    ("declaracion_anual_impuestos", ["declaracion_anual", "declaración_anual", "f22", "formulario_22"]),
    ("liquidacion_sueldo", ["liquidacion", "liquidación", "sueldo", "remuneracion", "remuneración", "renta"]),
    ("carnet_identidad",   ["carnet", "cedula", "cédula", "ci_", "dni", "identidad"]),             # sin «rut»: aparece en muchos documentos (el RUT del empleador, «cuenta RUT»…) y no es una cédula
    ("antiguedad_laboral", ["antiguedad", "antigüedad", "contrato", "laboral"]),                    # sin «empleador»: también está en el certificado de cotizaciones. Ante la duda queda «otro» (Sin clasificar)
    ("certificado_afp",    ["afp", "prevision", "previsión", "pension", "pensión", "retiro"]),
    ("libreta_ahorro",     ["libreta", "ahorro", "cartola", "cuenta_vista", "cuenta_rut", "cuentarut", "saldo"]),
    ("informe_deudas",     ["informe_de_deudas", "informe_deuda", "deudas", "dicom", "clave_unica", "claveunica"]),
    ("certificado_rsh",    ["rsh", "registro_social", "registro social", "hogares", "cas", "ficha_social", "ficha social"]),
]


# El clasificador y la lista de documentos requeridos nacieron por separado y usan
# nombres distintos para el mismo documento real (cartola/libreta de ahorro).
_TIPO_ALIAS: Dict[str, str] = {"libreta_ahorro": "cartola_ahorro"}


def clasificar_documento(nombre_archivo: str, mime_type: str = "") -> str:
    """Clasifica el tipo de documento según el nombre del archivo."""
    nombre_lower = (nombre_archivo or "").lower().replace(" ", "_").replace("-", "_")
    for tipo, keywords in _KEYWORDS_TIPO:
        if any(kw in nombre_lower for kw in keywords):
            return tipo
    return "otro"


def documentos_pendientes(docs_recibidos: List[Dict], datos: Optional[Dict] = None) -> Dict[str, int]:
    """Retorna cuántos documentos faltan por tipo según la calificación del cliente."""
    requeridos = _docs_requeridos(datos or {})
    conteo: Dict[str, int] = {t: 0 for t in requeridos}
    for doc in docs_recibidos:
        tipo = _TIPO_ALIAS.get(doc.get("tipo", ""), doc.get("tipo", ""))
        if tipo in conteo:
            conteo[tipo] += 1
    pendientes = {}
    for tipo, cfg in requeridos.items():
        faltantes = cfg["cantidad"] - conteo.get(tipo, 0)
        if faltantes > 0:
            pendientes[tipo] = faltantes
    return pendientes


def _lista_documentos_requeridos_texto(datos: Optional[Dict] = None) -> str:
    """Lista fija de documentos (con las mismas palabras de la lista de «Cotizar», y la misma fuente que valida los archivos) para que el bot la inserte tal cual —
    sin parafrasear, inventar cantidades ni agregar documentos que no se piden realmente."""
    return "\n".join(f"▸ {cfg['texto']}" for cfg in _docs_requeridos(datos or {}).values())


def resumen_documentos(docs_recibidos: List[Dict], datos: Optional[Dict] = None) -> str:
    """Genera 'Recibidos: .../Pendientes: ...' para inyectar en el prompt ESPERA_DOCS."""
    requeridos = _docs_requeridos(datos or {})
    conteo: Dict[str, int] = {t: 0 for t in requeridos}
    for doc in docs_recibidos:
        tipo = _TIPO_ALIAS.get(doc.get("tipo"), doc.get("tipo"))
        if tipo in conteo:
            conteo[tipo] += 1
    recibidos_labels  = [cfg["label"] for tipo, cfg in requeridos.items() if conteo.get(tipo, 0) >= cfg["cantidad"]]
    pendientes_labels = [cfg["label"] for tipo, cfg in requeridos.items() if conteo.get(tipo, 0) <  cfg["cantidad"]]
    rec = ", ".join(recibidos_labels)  if recibidos_labels  else "(ninguno)"
    pen = ", ".join(pendientes_labels) if pendientes_labels else "(ninguno)"
    return f"Recibidos: {rec}\nPendientes: {pen}"


# Palabras con las que el cliente nombra un documento en un mensaje de texto. Más estricto que _KEYWORDS_TIPO (que mira
# nombres de archivo): en una conversación "casa", "renta" o "ahorro" aparecen sin referirse a un documento.
# Cada alternativa es un conjunto de palabras que deben estar todas.
_PALABRAS_TEXTO_TIPO: List[tuple] = [
    ("carnet_identidad",   [{"carnet"}, {"cedula"}, {"identidad"}, {"ci"}]),
    ("libreta_ahorro",     [{"libreta"}, {"cartola"}]),
    ("certificado_afp",    [{"afp"}]),
    ("informe_deudas",     [{"cmf"}, {"dicom"}, {"informe", "deudas"}]),
    ("certificado_rsh",    [{"rsh"}, {"registro", "social"}]),
    ("liquidacion_sueldo", [{"liquidacion"}, {"liquidaciones"}]),
    ("antiguedad_laboral", [{"antiguedad"}]),
]
_MAX_PALABRAS_TEXTO_DOC = 12


def clasificar_texto_documento(texto: str) -> Optional[str]:
    """Tipo de documento que nombra un mensaje corto del cliente ("mi libreta de ahorro"), o None si no nombra
    ninguno o nombra varios (ambiguo)."""
    sin_tildes = unicodedata.normalize("NFD", (texto or "").lower())
    sin_tildes = "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn")
    palabras = re.findall(r"[a-z0-9]+", sin_tildes)
    if not palabras or len(palabras) > _MAX_PALABRAS_TEXTO_DOC:
        return None
    conjunto = set(palabras)
    tipos = [tipo for tipo, alternativas in _PALABRAS_TEXTO_TIPO if any(a <= conjunto for a in alternativas)]
    return tipos[0] if len(tipos) == 1 else None
