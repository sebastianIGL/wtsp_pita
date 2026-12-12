"""Documento de comisiones de un vendedor: el detalle de sus ventas confirmadas y lo que gana por cada una, en PDF (para descargar) y por correo (con el PDF adjunto).

Solo lo pueden generar y enviar owner y administradores (lo exige la ruta). Incluye únicamente las ventas CONFIRMADAS que ya tienen comisión definida; las que no, se anotan al final como
pendientes. Los montos van en UF y los pesos son aproximados, con la UF del día (si no se pudo leer, el documento sale solo en UF). Todo texto que viene de la base se escapa.
"""
import io
import re
import unicodedata
import uuid
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape as _xml

from app.clients.supabase import _supabase_request
from app.core.errors import AppError
from app.services import comisiones_vendedores as cv
from app.services import cotizacion as cz

_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
NOTA = "Incluye solo ventas confirmadas. Los montos en pesos son aproximados."
NOTA_BRUTO = "* Valor en bruto (sin descuentos previsionales)."
NOTA_UF = "** El cálculo de UF se considera el último día hábil del mes en que se concretó la venta."


_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


def _id_usuario(valor: Any) -> str:
    """El id de la persona, normalizado (un UUID en minúsculas); ``AppError`` 404 si trae caracteres que no puede tener."""
    texto = str(valor)
    if not _ID.match(texto):
        raise AppError("Esa persona no existe.", 404)
    try:
        return str(uuid.UUID(texto))
    except ValueError:
        return texto


def periodo_texto(mes: Optional[str]) -> str:
    return f"{_MESES[int(mes[5:7]) - 1]} {mes[:4]}" if mes else "todas las ventas confirmadas"


def _fecha_corta(iso: Optional[str]) -> str:
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso and re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso) else "—"


def _num2(n: Any) -> str:
    """1.234,56 con hasta dos decimales (sin ceros de más): en comisiones no se redondea a uno, para que los renglones sumen el total."""
    texto = f"{round(float(n) + 1e-9, 2):,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    return texto[:-3] if texto.endswith(",00") else (texto[:-1] if texto.endswith("0") else texto)


def _uf2(n: Any) -> str:
    return _num2(n) + " UF"


def _regla_texto(regla: Optional[Dict[str, Any]]) -> str:
    if not regla or not regla.get("valor"):
        return "—"
    return f"{_num2(regla['valor'])} %" if regla.get("tipo") == "pct" else f"{_uf2(regla['valor'])} fijas"


def _pesos(uf: float, valor_uf: Optional[float]) -> Optional[str]:
    p = cz.clp_aprox(uf, valor_uf)
    return cz.fmt_clp(p) if p is not None else None


async def armar(usuario_id: str, mes: Optional[str], uf: Optional[Dict[str, Any]], hoy: date, emite: Optional[str] = None) -> Dict[str, Any]:
    """Los datos del documento. ``AppError`` 404 si la persona no existe y 409 si no tiene ventas confirmadas con comisión en ese período."""
    uid = _id_usuario(usuario_id)
    filas = await _supabase_request("GET", "/Usuario", params={"id": f"eq.{uid}", "select": "id,nombre,correo", "limit": "1"}) or []
    if not filas:
        raise AppError("Esa persona no existe.", 404)
    resumen = await cv.resumen(mes)
    if not resumen.get("disponible"):
        raise AppError("Las comisiones por proyecto todavía no están configuradas en la base de datos.", 503)
    v = next((x for x in resumen["vendedores"] if x.get("usuario_id") == uid), None)
    filas_v = [d for d in (v or {}).get("detalle", []) if d["etapa"] == "compra"]
    con = [d for d in filas_v if d.get("comision_uf") is not None]
    if not con:
        raise AppError(f"{filas[0].get('nombre') or 'Esa persona'} no tiene ventas confirmadas con comisión definida en {periodo_texto(mes)}.", 409)
    ufv = float(uf["valor"]) if uf and uf.get("valor") else None
    total = round(sum(d["comision_uf"] for d in con), 2)
    bonos = [dict(b) for b in (v or {}).get("bonos") or [] if b["cantidad"] > 0]    # solo los ya ganados: un bono por cada 3 ventas completas de un mismo proyecto de la planilla (en pesos)
    bonos_clp = sum(b["total_clp"] for b in bonos)
    con_bonos = None
    if bonos_clp:
        base_clp = cz.clp_aprox(total, ufv)
        con_bonos = cz.fmt_clp(base_clp + bonos_clp) if base_clp is not None else None
    return {"vendedor": {"nombre": cz._limpio(filas[0].get("nombre")) or "Vendedor", "correo": filas[0].get("correo")}, "mes": mes, "periodo": periodo_texto(mes),
            "ventas": [{"fecha": d.get("vendida_en"), "cliente": cz._limpio(d["cliente"], 60), "proyecto": cz._limpio(d["proyecto"], 80), "tipologia": cz._limpio(d.get("tipologia") or "", 40) or None,
                        "valor_uf": d.get("precio_uf"), "precio_final": bool(d.get("precio_final")), "regla": _regla_texto(d.get("regla")), "comision_uf": d["comision_uf"]}
                       for d in sorted(con, key=lambda d: (d.get("vendida_en") or "", d["cliente"]))],
            "total_uf": total, "total_pesos": _pesos(total, ufv), "bonos": bonos, "bonos_clp": bonos_clp, "total_con_bonos": con_bonos, "sin_comision": len(filas_v) - len(con),
            "pendientes": [{"cliente": cz._limpio(d["cliente"], 60), "proyecto": cz._limpio(d["proyecto"], 80), "motivo": d.get("motivo") or "falta la comisión del proyecto"}
                           for d in filas_v if d.get("comision_uf") is None],
            "uf": {"valor": ufv, "fecha": str(uf.get("fecha") or "")} if ufv else None, "emitido": hoy.isoformat(), "emite": cz._limpio(emite) or None}


def exigir_todo_definido(doc: Dict[str, Any]) -> None:
    """Un documento solo se ENVÍA si todas las ventas confirmadas tienen su comisión calculada (descargarlo para revisarlo sí se puede). ``AppError`` 409 que dice qué falta."""
    pend = doc.get("pendientes") or []
    if not pend:
        return
    distintos = list(dict.fromkeys((p["proyecto"], p["motivo"]) for p in pend))[:3]
    detalle = "; ".join(f"{proyecto} ({motivo})" for proyecto, motivo in distintos)
    raise AppError(f"No se envió nada: {doc['vendedor']['nombre']} tiene {len(pend)} venta{'s' if len(pend) != 1 else ''} confirmada{'s' if len(pend) != 1 else ''} sin comisión definida por el administrador: {detalle}. "
                   "Define la comisión del proyecto (o escribe el precio final de la venta) y vuelve a enviar.", 409)


def asunto(doc: Dict[str, Any]) -> str:
    return cz._limpio(f"Tus comisiones – {doc['periodo']}", cz.ASUNTO_MAX)


def nombre_archivo(doc: Dict[str, Any]) -> str:
    base = unicodedata.normalize("NFKD", f"Comisiones {doc['vendedor']['nombre']} {doc['mes'] or 'total'}").encode("ascii", errors="ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_")[:80] + ".pdf"


def html_correo(doc: Dict[str, Any], con_excel: bool = False) -> str:
    n = len(doc["ventas"])
    pesos = f" (aprox. {_xml(doc['total_pesos'])}**)" if doc.get("total_pesos") else ""
    bonos = (f'<p style="margin:0 0 14px;">Además, ganaste <b>{_xml(cz.fmt_clp(doc["bonos_clp"]))}</b> en bonos (uno por cada {cv.BONO_CADA} ventas completas de un mismo proyecto)'
             f'{"; en total, aprox. <b>" + _xml(doc["total_con_bonos"]) + "</b>" if doc.get("total_con_bonos") else ""}.</p>') if doc.get("bonos_clp") else ""
    excel = '<p style="margin:0 0 14px;">Con el Excel adjunto puedes estimar cuánto ganarías con más ventas: cambia la UF o el número de ventas y se recalcula solo.</p>' if con_excel else ""
    firma = f"<br><br>{_xml(doc['emite'])}" if doc.get("emite") else ""
    pendiente = f'<p style="font-size:12px;color:#8a5a00;">{doc["sin_comision"]} venta(s) confirmada(s) todavía no tiene(n) comisión definida y no está(n) incluida(s).</p>' if doc.get("sin_comision") else ""
    return f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:auto;color:#222;">
      <h2 style="color:#1e3a5f;margin-bottom:4px;">Tus comisiones</h2>
      <p style="margin:0 0 14px;">Hola {_xml(doc['vendedor']['nombre'])}, te enviamos el detalle de tus comisiones de <b>{_xml(doc['periodo'])}</b>: {n} venta{'s' if n != 1 else ''} confirmada{'s' if n != 1 else ''},
        con un total de <b>{_xml(_uf2(doc['total_uf']))}</b>*{pesos}. El detalle va en el PDF adjunto.</p>
      {bonos}{excel}{pendiente}
      <p style="font-size:12px;color:#777;margin:0 0 4px;">{_xml(NOTA_BRUTO)}</p>
      <p style="font-size:12px;color:#777;margin:0 0 4px;">{_xml(NOTA_UF)}</p>
      <p style="font-size:12px;color:#777;">{_xml(NOTA)}</p>
      <p style="font-size:14px;">Cualquier duda, responde este correo.{firma}</p>
    </div>"""


def generar_pdf(doc: Dict[str, Any]) -> bytes:
    """El PDF (una o más hojas A4: la tabla se corta sola y repite su encabezado)."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    azul, gris, tenue = colors.HexColor("#1e3a5f"), colors.HexColor("#5b6472"), colors.HexColor("#e8f0fe")
    base = ParagraphStyle("base", fontName="Helvetica", fontSize=9, leading=11.5, textColor=colors.HexColor("#222222"))
    chico = ParagraphStyle("chico", parent=base, fontSize=8, leading=10.5, textColor=gris)
    titulo = ParagraphStyle("titulo", parent=base, fontName="Helvetica-Bold", fontSize=20, leading=24, textColor=azul)
    derecha = ParagraphStyle("derecha", parent=base, alignment=TA_RIGHT)
    cab = ParagraphStyle("cab", parent=base, fontName="Helvetica-Bold", fontSize=8, textColor=colors.white)
    cab_der = ParagraphStyle("cab_der", parent=cab, alignment=TA_RIGHT)
    negrita_der = ParagraphStyle("negrita_der", parent=derecha, fontName="Helvetica-Bold", textColor=azul)

    def P(texto: Any, estilo=base) -> Paragraph:
        return Paragraph(_xml(cz._latin(str(texto))), estilo)

    ancho = A4[0] - 36 * mm
    historia: List[Any] = []
    logo = cz._logo_pdf(40 * mm)
    sub = P(f"{doc['vendedor']['nombre']} · {doc['periodo']}", ParagraphStyle("sub", parent=base, fontSize=12, leading=15, textColor=gris))
    emitido = P(f"Emitido el {cz.fecha_larga(doc['emitido'])}", derecha)
    if logo is not None:
        logo.hAlign = "RIGHT"
        cabecera = Table([[P("Comisiones", titulo), logo], [sub, emitido]], colWidths=[ancho * 0.6, ancho * 0.4])
        cabecera.setStyle(TableStyle([("VALIGN", (0, 0), (-1, 0), "MIDDLE"), ("VALIGN", (0, 1), (-1, 1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    else:
        cabecera = Table([[P("Comisiones", titulo), emitido], [sub, ""]], colWidths=[ancho * 0.65, ancho * 0.35])
        cabecera.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "BOTTOM"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("SPAN", (0, 1), (1, 1))]))
    historia += [cabecera, Spacer(1, 10)]

    ufv = (doc.get("uf") or {}).get("valor")
    filas: List[List[Any]] = [[P("Fecha", cab), P("Cliente", cab), P("Proyecto", cab), P("Valor", cab_der), P("Comisión*", cab_der), P("Total", cab_der)]]
    final = False
    for v in doc["ventas"]:
        final = final or v["precio_final"]
        valor = (cz.fmt_uf(v["valor_uf"]) + (" †" if v["precio_final"] else "")) if v.get("valor_uf") else "—"
        pesos = _pesos(v["comision_uf"], ufv)
        filas.append([P(_fecha_corta(v["fecha"])), P(v["cliente"]), P(v["proyecto"] + (f" · {v['tipologia']}" if v.get("tipologia") else "")), P(valor, derecha), P(v["regla"], derecha),
                      Paragraph(_xml(cz._latin(_uf2(v["comision_uf"]))) + (f'<br/><font size="7" color="#5b6472">aprox. {_xml(pesos)}**</font>' if pesos else ""), derecha)])
    pesos_total = f"aprox. {doc['total_pesos']}**" if doc.get("total_pesos") else ""
    filas.append([P(""), P(""), P("Total de comisiones*", ParagraphStyle("t", parent=base, fontName="Helvetica-Bold", textColor=azul)), P(""), P(""),
                  Paragraph(_xml(cz._latin(_uf2(doc["total_uf"]))) + (f'<br/><font size="7" color="#5b6472">{_xml(pesos_total)}</font>' if pesos_total else ""), negrita_der)])
    tabla = Table(filas, colWidths=[ancho * 0.11, ancho * 0.2, ancho * 0.27, ancho * 0.14, ancho * 0.11, ancho * 0.17], repeatRows=1)
    tabla.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), azul), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 1), (-1, -2), 0.4, colors.HexColor("#d9dfe8")),
                               ("BACKGROUND", (0, -1), (-1, -1), tenue), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                               ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
    historia.append(tabla)
    if doc.get("bonos"):
        fb: List[List[Any]] = [[P("Bonos (un bono por cada %d ventas completas)" % cv.BONO_CADA, cab), P("Ventas", cab_der), P("Bonos ganados", cab_der), P("Bono", cab_der), P("Total", cab_der)]]
        for b in doc["bonos"]:
            fb.append([P(b["plan"]), P(b["ventas"], derecha), P(b["cantidad"], derecha), P(cz.fmt_clp(b["bono_clp"]), derecha), P(cz.fmt_clp(b["total_clp"]), derecha)])
        fb.append([P("Total de bonos", ParagraphStyle("tb", parent=base, fontName="Helvetica-Bold", textColor=azul)), P(""), P(""), P(""), P(cz.fmt_clp(doc["bonos_clp"]), negrita_der)])
        if doc.get("total_con_bonos"):
            fb.append([P("Total a ganar (comisiones + bonos, aprox.)", ParagraphStyle("tg", parent=base, fontName="Helvetica-Bold", textColor=azul)), P(""), P(""), P(""), P(doc["total_con_bonos"], negrita_der)])
        tb = Table(fb, colWidths=[ancho * 0.44, ancho * 0.1, ancho * 0.15, ancho * 0.15, ancho * 0.16], repeatRows=1)
        tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), azul), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 1), (-1, -3), 0.4, colors.HexColor("#d9dfe8")),
                                ("BACKGROUND", (0, -2 if doc.get("total_con_bonos") else -1), (-1, -1), tenue), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                                ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
        historia += [Spacer(1, 10), tb]
    notas = [NOTA_BRUTO, NOTA_UF, NOTA]
    if final:
        notas.append("† Precio final de venta informado al confirmar la venta (por ejemplo, con un descuento de oferta).")
    if doc.get("sin_comision"):
        notas.append(f"{doc['sin_comision']} venta(s) confirmada(s) todavía no tiene(n) comisión definida y no está(n) incluida(s) en el total.")
    if ufv:
        fecha_uf = doc["uf"].get("fecha") or ""
        del_dia = f" del {cz.fecha_larga(fecha_uf)}" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha_uf) else ""
        notas.append(f"Pesos calculados con la UF{del_dia}: {cz.fmt_clp(ufv)}.")
    historia += [Spacer(1, 8)] + [P(n, chico) for n in notas]

    def pie(canvas, pdf):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(gris)
        canvas.drawString(18 * mm, 10 * mm, "QueSubsidio · quesubsidio.cl")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Página {pdf.page}")
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm, title=cz._latin(asunto(doc)), author="QueSubsidio",
                      subject="Detalle de comisiones").build(historia, onFirstPage=pie, onLaterPages=pie)
    return buf.getvalue()


async def registrar_envio(destinatario: str, asunto_: str, ok: bool, detalle: Optional[str]) -> None:
    """Deja el envío en el log de correos del panel (mejor esfuerzo: si falla, el correo ya salió)."""
    try:
        await _supabase_request("POST", "/log_correos", json={"tipo": "comisiones", "destinatario": destinatario[:200], "asunto": asunto_[:200], "estado": "enviado" if ok else "error",
                                                             "detalle_error": (detalle or None) and detalle[:500]}, extra_headers={"Prefer": "return=minimal"})
    except Exception:
        pass
