"""Estimador de comisión de un vendedor, en Excel: la planilla «Estimador de Comisión Broker — Venta de Propiedades Valores BRUTOS» con fórmulas, lista para descargar y enviar.

Funciona como la planilla del dueño:
  1. La celda azul B6 trae el valor de la UF del día (se puede cambiar).
  2. En «N° Ventas Estimadas» (azul y amarilla) parte con las ventas CONFIRMADAS del vendedor en ese proyecto; las puede cambiar para estimar cuántas espera concretar.
  3. Las celdas negras son fórmulas y se recalculan solas: comisión nuestra, comisión por venta, bonos y total.
  4. El bono se gana cada 3 ventas completas (no por cada venta individual), con la condición indicada en cada fila.
  comisión nuestra (UF)  = ticket × %                   comisión por venta ($) = comisión nuestra × % Comisión Broker × UF
  bonos ($)              = (ventas ÷ 3, entero) × bono    total ($)              = ventas × comisión por venta + bonos
  «+ Bonos adicionales»: bonos de campaña o de temporada (no siempre hay): se anota el nombre y el monto en $ y se suman al «TOTAL A GANAR».
Solo owner y administradores lo generan (lo exige la ruta). Las ventas de proyectos que no están en la planilla no entran al estimador: salen en la segunda hoja, «Ventas confirmadas».
"""
import re
import unicodedata
from datetime import date
from typing import Any, Dict, Optional

from app.clients.supabase import _supabase_request
from app.core.errors import AppError
from app.services import comisiones_vendedores as cv
from app.services.comisiones_documento import NOTA_BRUTO, NOTA_UF, _id_usuario, periodo_texto
from app.services.xlsx_basico import Libro

AZUL_ENCABEZADO, AMARILLO, GRIS_TOTAL = "2B4C7E", "FFFF00", "DDE3F3"
FILAS_BONOS_ADICIONALES = 5
PRIMERA_FILA = 10                        # la primera fila de planes (la B6 es la UF: así dicen las instrucciones)
CELDA_UF = "B6"


def _num(v: Any) -> Optional[float]:
    return cv._numero(v)


async def armar(usuario_id: str, mes: Optional[str], uf: Optional[Dict[str, Any]], hoy: date, emite: Optional[str] = None) -> Dict[str, Any]:
    """Los datos del estimador. ``AppError`` 404 si la persona no existe y 503 si todavía no hay planes de comisión en la base."""
    uid = _id_usuario(usuario_id)
    filas = await _supabase_request("GET", "/Usuario", params={"id": f"eq.{uid}", "select": "id,nombre,correo", "limit": "1"}) or []
    if not filas:
        raise AppError("Esa persona no existe.", 404)
    planes, _ = await cv.cargar_planes()
    if not planes:
        raise AppError("Todavía no hay planes de comisión cargados en la base de datos (falta el SQL de la planilla).", 503)
    resumen = await cv.resumen(mes)
    if not resumen.get("disponible"):
        raise AppError("Las comisiones por proyecto todavía no están configuradas en la base de datos.", 503)
    vendedor = next((x for x in resumen["vendedores"] if x.get("usuario_id") == uid), None)
    ventas = [d for d in (vendedor or {}).get("detalle", []) if d["etapa"] == "compra"]
    cuenta: Dict[str, int] = {}
    for d in ventas:
        if d.get("plan_clave"):
            cuenta[d["plan_clave"]] = cuenta.get(d["plan_clave"], 0) + 1
    ufv = float(uf["valor"]) if uf and uf.get("valor") else None
    filas_plan = []
    for p in planes.values():
        nuestro, broker = _num(p.get("porcentaje_comision")), _num(p.get("porcentaje_broker"))
        if nuestro is None or broker is None:              # un plan sin las dos columnas: su porcentaje es el efectivo y el broker se lleva todo
            nuestro, broker = _num(p.get("porcentaje")) or 0.0, 100.0
        filas_plan.append({"clave": p["clave"], "nombre": p["nombre"], "ticket_uf": _num(p.get("ticket_uf")) or 0.0, "pct_comision": nuestro, "pct_broker": broker, "condicion": p.get("condicion") or "",
                           "bono_clp": _num(p.get("bono_3_clp")) or 0.0, "confirmadas": cuenta.get(p["clave"], 0)})
    return {"vendedor": {"nombre": re.sub(r"\s{2,}", " ", str(filas[0].get("nombre") or "Vendedor")).strip()[:80], "correo": filas[0].get("correo")}, "mes": mes, "periodo": periodo_texto(mes),
            "uf": {"valor": ufv, "fecha": str(uf.get("fecha") or "")} if ufv else None, "emitido": hoy.isoformat(), "emite": emite, "planes": filas_plan,
            "ventas": [{"fecha": d.get("vendida_en"), "cliente": d["cliente"], "proyecto": d["proyecto"], "plan": d.get("plan"), "comision_uf": d.get("comision_uf"), "motivo": d.get("motivo")} for d in ventas]}


def calcular(fila: Dict[str, Any], ventas: float, uf: Optional[float]) -> Dict[str, float]:
    """Lo que dan las fórmulas de una fila (el mismo cálculo que escribe en el Excel; se usa para los valores guardados y para probarlas)."""
    nuestra = fila["ticket_uf"] * fila["pct_comision"] / 100.0
    por_venta = nuestra * fila["pct_broker"] / 100.0 * (uf or 0.0)
    bonos = int(ventas // cv.BONO_CADA) * fila["bono_clp"]
    return {"comision_nuestra_uf": nuestra, "por_venta": por_venta, "bonos": bonos, "total": ventas * por_venta + bonos}


def nombre_archivo(datos: Dict[str, Any]) -> str:
    base = unicodedata.normalize("NFKD", f"Estimador Comisiones {datos['vendedor']['nombre']} {datos['mes'] or 'total'}").encode("ascii", errors="ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", base).strip("_")[:80] + ".xlsx"


def generar_xlsx(datos: Dict[str, Any]) -> bytes:
    libro = Libro()
    E = libro.estilo
    titulo, sub, nota = E(negrita=True, tam=16, color="1F1F1F"), E(cursiva=True, color="595959"), E(cursiva=True, color="595959", tam=10)
    etiqueta = E(negrita=True, tam=12)
    uf_entrada = E(color="0000FF", relleno=AMARILLO, formato='"$"#,##0.00', bloqueada=False, negrita=True, borde=True, horizontal="right")
    encabezado = E(negrita=True, color="FFFFFF", relleno=AZUL_ENCABEZADO, borde=True, horizontal="center", ajustar=True)
    proyecto = E(negrita=True, borde=True, ajustar=True)
    azul_num, azul_pct = E(color="0000FF", borde=True, formato="#,##0", horizontal="right", bloqueada=False), E(color="0000FF", borde=True, formato="0.00%", horizontal="right", bloqueada=False)
    azul_pesos = E(color="0000FF", borde=True, formato='"$"#,##0', horizontal="right", bloqueada=False)
    negro_uf, negro_pesos, negro_ent = E(borde=True, formato="#,##0.00", horizontal="right"), E(borde=True, formato='"$"#,##0', horizontal="right"), E(borde=True, formato="0", horizontal="center")
    condicion = E(borde=True, ajustar=True, tam=10)
    ventas_est = E(color="0000FF", negrita=True, relleno=AMARILLO, borde=True, formato="0", horizontal="center", bloqueada=False)
    total_txt, total_ent, total_pesos = E(negrita=True, relleno=GRIS_TOTAL, borde=True), E(negrita=True, relleno=GRIS_TOTAL, borde=True, formato="0", horizontal="center"), E(negrita=True, relleno=GRIS_TOTAL, borde=True, formato='"$"#,##0', horizontal="right")
    seccion, texto = E(negrita=True, tam=12), E(ajustar=False)
    entrada_texto = E(color="0000FF", borde=True, bloqueada=False)
    total_grande = E(negrita=True, tam=12, color="FFFFFF", relleno=AZUL_ENCABEZADO, borde=True)
    total_grande_pesos = E(negrita=True, tam=12, color="FFFFFF", relleno=AZUL_ENCABEZADO, borde=True, formato='"$"#,##0', horizontal="right")
    h = libro.hoja("Estimador")
    h.protegida, h.horizontal = True, True                               # las celdas negras no se editan (las azules sí); sin clave, para poder desbloquear si hace falta
    for c, ancho in enumerate([30, 12, 9, 15, 14, 30, 13, 15, 18, 17, 17, 18], 1):
        h.anchos[c] = ancho
    nombre = datos["vendedor"]["nombre"]
    h.texto(1, 1, "Estimador de Comisión — Venta de Propiedades · Valores BRUTOS", titulo)
    h.texto(2, 1, f"Comisión que gana {nombre} por cada venta directa que concreta · {datos['periodo']}", sub)
    h.texto(4, 1, "Celdas azules = tú las ingresas / editas.  Celdas negras = fórmulas (no editar).", sub)
    h.texto(6, 1, "Valor UF (hoy)", etiqueta)
    ufv = (datos.get("uf") or {}).get("valor")
    h.numero(6, 2, ufv, uf_entrada) if ufv else h.vacia(6, 2, uf_entrada)
    h.texto(7, 1, "Actualiza este valor con la UF del día para recalcular todo el estimador." + (f" (UF del {datos['uf']['fecha'][8:10]}/{datos['uf']['fecha'][5:7]}/{datos['uf']['fecha'][:4]})" if ufv and len(datos["uf"].get("fecha") or "") == 10 else ""), nota)
    h.alturas[9] = 45
    for c, t in enumerate(["Proyecto", "Ticket (UF)", "%", "Comisión nuestra (UF)", "% Comisión Broker", "Condición del Bono", "Ventas confirmadas", "N° Ventas Estimadas", "Comisión por Venta ($)",
                           "Bono cada 3 ventas ($)", "Bonos ganados ($)", "Total Comisión ($)"], 1):
        h.texto(9, c, t, encabezado)
    f0 = PRIMERA_FILA
    tot_conf = tot_est = tot_bonos = tot_total = 0.0
    for n, p in enumerate(datos["planes"]):
        r = f0 + n
        h.alturas[r] = 32
        calc = calcular(p, p["confirmadas"], ufv)
        tot_conf += p["confirmadas"]; tot_est += p["confirmadas"]; tot_bonos += calc["bonos"]; tot_total += calc["total"]
        h.texto(r, 1, p["nombre"], proyecto)
        h.numero(r, 2, p["ticket_uf"], azul_num)
        h.numero(r, 3, p["pct_comision"] / 100.0, azul_pct)
        h.formula(r, 4, f"B{r}*C{r}", calc["comision_nuestra_uf"], negro_uf)
        h.numero(r, 5, p["pct_broker"] / 100.0, azul_pct)
        h.texto(r, 6, p["condicion"], condicion)
        h.numero(r, 7, p["confirmadas"], negro_ent)
        h.numero(r, 8, p["confirmadas"], ventas_est)
        h.formula(r, 9, f"D{r}*E{r}*${CELDA_UF[0]}${CELDA_UF[1:]}", calc["por_venta"], negro_pesos)
        h.numero(r, 10, p["bono_clp"], azul_pesos) if p["bono_clp"] else h.vacia(r, 10, azul_pesos)
        h.formula(r, 11, f"INT(H{r}/{cv.BONO_CADA})*J{r}", calc["bonos"], negro_pesos)
        h.formula(r, 12, f"H{r}*I{r}+K{r}", calc["total"], negro_pesos)
    fin = f0 + len(datos["planes"]) - 1
    rt = fin + 1
    h.texto(rt, 1, "TOTAL ESTIMADO", total_txt)
    for c in (2, 3, 4, 5, 6, 9, 10):
        h.vacia(rt, c, total_txt)
    h.formula(rt, 7, f"SUM(G{f0}:G{fin})", tot_conf, total_ent)
    h.formula(rt, 8, f"SUM(H{f0}:H{fin})", tot_est, total_ent)
    h.formula(rt, 11, f"SUM(K{f0}:K{fin})", tot_bonos, total_pesos)
    h.formula(rt, 12, f"SUM(L{f0}:L{fin})", tot_total, total_pesos)
    h.validaciones.append((f"H{f0}:H{fin}", "whole", "greaterThanOrEqual", "0", "Escribe un número entero de ventas (0 o más)."))
    h.validaciones.append((CELDA_UF, "decimal", "greaterThan", "0", "Escribe el valor de la UF (un número mayor que cero)."))
    # ── + Bonos adicionales (de campaña o de temporada: no siempre hay; se escriben a mano y se suman al total) ──
    rb = rt + 2
    h.texto(rb, 1, "+ Bonos adicionales (de campaña o de temporada, si hay)", seccion)
    h.texto(rb + 1, 1, "Nombre del bono", encabezado)
    for c in range(2, 12):
        h.vacia(rb + 1, c, encabezado)
    h.combinadas.append(f"A{rb + 1}:K{rb + 1}")
    h.texto(rb + 1, 12, "Monto ($)", encabezado)
    ini, fin_b = rb + 2, rb + 1 + FILAS_BONOS_ADICIONALES
    for r in range(ini, fin_b + 1):
        h.vacia(r, 1, entrada_texto)
        for c in range(2, 12):
            h.vacia(r, c, entrada_texto)
        h.combinadas.append(f"A{r}:K{r}")
        h.vacia(r, 12, azul_pesos)
    h.validaciones.append((f"L{ini}:L{fin_b}", "decimal", "greaterThanOrEqual", "0", "Escribe un monto en pesos (0 o más)."))
    rs = fin_b + 1
    h.texto(rs, 1, "Total bonos adicionales", total_txt)
    for c in range(2, 12):
        h.vacia(rs, c, total_txt)
    h.formula(rs, 12, f"SUM(L{ini}:L{fin_b})", 0.0, total_pesos)
    rg = rs + 1
    h.alturas[rg] = 22
    h.texto(rg, 1, "TOTAL A GANAR (comisiones + bonos)", total_grande)
    for c in range(2, 12):
        h.vacia(rg, c, total_grande)
    h.formula(rg, 12, f"L{rt}+L{rs}", tot_total, total_grande_pesos)
    r = rg + 2
    h.texto(r, 1, "Cómo usarlo:", seccion)
    for i, linea in enumerate([f"1. Verifica el Valor UF del día en la celda azul {CELDA_UF}.",
                               "2. En la columna «N° Ventas Estimadas» (azul y amarilla) parte tu número de ventas confirmadas; cámbialo para estimar cuántas ventas esperas concretar por proyecto.",
                               "3. Las columnas negras se recalculan solas: comisión por venta, bonos y total a ganar.",
                               f"4. El bono se gana cada {cv.BONO_CADA} ventas completas (no por cada venta individual); además debe cumplirse la condición indicada en cada fila.",
                               "5. Si hay un bono de campaña o de temporada, anótalo en «+ Bonos adicionales» (nombre y monto en $): se suma al TOTAL A GANAR.",
                               "La hoja «Ventas confirmadas» lista las ventas que ya cuentan para ti.",
                               NOTA_BRUTO, NOTA_UF], 1):
        h.texto(r + i, 1, linea, texto)
    # ── segunda hoja: las ventas confirmadas ──
    v = libro.hoja("Ventas confirmadas")
    v.horizontal = True
    for c, ancho in enumerate([13, 30, 32, 26, 16, 18], 1):
        v.anchos[c] = ancho
    v.texto(1, 1, f"Ventas confirmadas de {nombre} · {datos['periodo']}", titulo)
    v.alturas[3] = 30
    for c, t in enumerate(["Fecha", "Cliente", "Proyecto", "Fila del estimador", "Comisión (UF)", "Comisión ($)"], 1):
        v.texto(3, c, t, encabezado)
    celda_fecha = E(borde=True, horizontal="center")
    celda_txt = E(borde=True, ajustar=True)
    por_definir = E(borde=True, cursiva=True, color="8A5A00", ajustar=True)
    suma_uf = 0.0
    for n, d in enumerate(datos["ventas"]):
        r = 4 + n
        v.texto(r, 1, f"{d['fecha'][8:10]}/{d['fecha'][5:7]}/{d['fecha'][:4]}" if d.get("fecha") else "", celda_fecha)
        v.texto(r, 2, d["cliente"], celda_txt)
        v.texto(r, 3, d["proyecto"], celda_txt)
        v.texto(r, 4, d.get("plan") or "— sin fila —", celda_txt)
        if d.get("comision_uf") is None:
            v.texto(r, 5, d.get("motivo") or "por definir", por_definir)
            v.vacia(r, 6, por_definir)
        else:
            suma_uf += d["comision_uf"]
            v.numero(r, 5, d["comision_uf"], negro_uf)
            v.formula(r, 6, f"E{r}*Estimador!${CELDA_UF[0]}${CELDA_UF[1:]}", d["comision_uf"] * (ufv or 0.0), negro_pesos)
    if datos["ventas"]:
        rf = 4 + len(datos["ventas"])
        v.texto(rf, 1, "TOTAL", total_txt)
        for c in (2, 3, 4):
            v.vacia(rf, c, total_txt)
        v.formula(rf, 5, f"SUM(E4:E{rf - 1})", suma_uf, E(negrita=True, relleno=GRIS_TOTAL, borde=True, formato="#,##0.00", horizontal="right"))
        v.formula(rf, 6, f"SUM(F4:F{rf - 1})", suma_uf * (ufv or 0.0), total_pesos)
    else:
        v.texto(4, 1, "Todavía no hay ventas confirmadas en este período.", sub)
    v.texto(5 + len(datos["ventas"]) + 1, 1, "La comisión de cada venta es la de su fila de la planilla (ticket × % × % Comisión Broker). Los pesos usan la UF de la celda B6 del estimador.", nota)
    return libro.bytes()
