"""Clientes más interesados (panel de administración, solo owner y administradores): quién envió documentos y quién pidió un ejecutivo, de TODOS los ejecutivos, y si ya los están atendiendo.

Dos listas:
  · ``documentos``: clientes con al menos un documento vigente. Por cada uno: documentos recibidos contra requeridos (los mismos que el bot pide), el último documento y la atención.
  · ``solicitan``: clientes que pidieron hablar con un ejecutivo (``Prospecto.quiere_contacto_ejecutivo``), con la fecha en que lo pidieron (``Prospecto.pidio_ejecutivo_en``).

ATENCIÓN. Un cliente está «atendido» cuando, DESPUÉS de su referencia (el último documento, o el momento en que pidió ejecutivo), una PERSONA del equipo hizo algo: una llamada contestada,
una nota (las del bot o del sistema no cuentan: no tienen usuario), una cotización o un cambio de estado hecho a mano (los que sube el bot solos —«Primer WA», «Interesado», «Enviando docs», «Por
evaluar»— no cuentan: el bot los cambia aunque nadie haya atendido). Si nadie hizo nada: «reciente» antes de 24 h, amarillo desde 24 h y rojo desde 48 h. Solo lectura.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.clients.supabase import _supabase_request
from app.services.comisiones import _leer, _no_existe
from app.services.documentos import _CAMPOS_CALIFICACION, _docs_requeridos, datos_de_documentos, documentos_pendientes
from app.services.documentos_prospecto import falta_columna_descartado

logger = logging.getLogger("wtsp_pita")

HORAS_AMARILLO, HORAS_ROJO = 24, 48
LOTE = 100
# Estados que cambia el bot solo (no son atención de una persona): «Sin contactar», «Primer WA», y los que siguen a la conversación (``ESTADO_POR_PASO``).
ESTADOS_AUTOMATICOS = frozenset({"sin_contactar", "primer_wtsp", "interesado", "enviando_docs", "por_evaluar"})
# Cerrados: los que ya no necesitan atención. «Compra» (venta lograda) cuenta como cerrado: sus documentos quedan guardados, pero no hay nada pendiente que atender (se ven con «Mostrar también cerrados»).
ESTADOS_CERRADOS = frozenset({"no_interesado", "no_califica", "cierre_perdido", "descartado", "compra"})


def _fecha(v: Any) -> Optional[datetime]:
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _iso(t: Optional[datetime]) -> Optional[str]:
    return t.isoformat() if t else None


async def _por_ids(ruta: str, columna: str, ids: Iterable[Any], select: str, extra: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Lee ``ruta`` donde ``columna`` está en ``ids`` (de a ``LOTE``, para no armar una dirección enorme)."""
    ids = sorted({str(i) for i in ids if i is not None})
    filas: List[Dict[str, Any]] = []
    for i in range(0, len(ids), LOTE):
        filas += await _leer(ruta, {columna: f"in.({','.join(ids[i:i + LOTE])})", "select": select, "order": f"{columna}.asc", **(extra or {})})
    return filas


async def _tabla_o_vacia(ruta: str, columna: str, ids: Iterable[Any], select: str) -> List[Dict[str, Any]]:
    try:
        return await _por_ids(ruta, columna, ids, select)
    except Exception as e:
        if _no_existe(e):
            return []
        raise


def calcular_documentos(docs: List[Dict[str, Any]], prospecto: Dict[str, Any]) -> Dict[str, Any]:
    """Recibidos contra requeridos (según lo que ya se sabe del cliente, como lo hace el bot), lo que falta y cuántos están sin clasificar. Función pura."""
    datos = datos_de_documentos(prospecto)
    requeridos = _docs_requeridos(datos)
    pendientes = documentos_pendientes([{"tipo": d.get("tipo")} for d in docs], datos)
    total = sum(cfg["cantidad"] for cfg in requeridos.values())
    faltan = [{"tipo": t, "nombre": requeridos[t]["label"], "faltan": n} for t, n in pendientes.items() if t in requeridos]
    return {"recibidos": total - sum(f["faltan"] for f in faltan), "requeridos": total, "faltan": faltan,
            "sin_clasificar": sum(1 for d in docs if d.get("tipo") == "otro"), "total": len(docs)}


def calcular_atencion(referencia: Optional[datetime], eventos: List[Tuple[datetime, str]], sin_respuesta: List[datetime], ahora: datetime) -> Dict[str, Any]:
    """``estado``: «atendido» | «amarillo» | «rojo» | «reciente». ``eventos``: lo que hizo una persona del equipo, como (cuándo, qué). Función pura."""
    if referencia is None:
        return {"estado": "reciente", "horas": None, "desde": None, "por": None, "atendido_en": None, "tardo_horas": None, "intentos": 0}
    despues = sorted((t, q) for t, q in eventos if t > referencia)
    intentos = sum(1 for t in sin_respuesta if t > referencia)
    horas = max(0.0, (ahora - referencia).total_seconds() / 3600)
    if despues:
        t, q = despues[0]
        return {"estado": "atendido", "horas": round(horas, 1), "desde": _iso(referencia), "por": q, "atendido_en": _iso(t), "tardo_horas": round((t - referencia).total_seconds() / 3600, 1), "intentos": intentos}
    estado = "rojo" if horas >= HORAS_ROJO else "amarillo" if horas >= HORAS_AMARILLO else "reciente"
    return {"estado": estado, "horas": round(horas, 1), "desde": _iso(referencia), "por": None, "atendido_en": None, "tardo_horas": None, "intentos": intentos}


async def _leer_prospectos(filtro: Dict[str, str], select: str) -> List[Dict[str, Any]]:
    try:
        return await _leer("/Prospecto", {**filtro, "select": select, "order": "id.asc"})
    except Exception as e:
        if "pidio_ejecutivo_en" in select and getattr(getattr(e, "response", None), "status_code", None) in (400, 404):       # todavía sin el SQL de la fecha
            return await _leer("/Prospecto", {**filtro, "select": select.replace(",pidio_ejecutivo_en", ""), "order": "id.asc"})
        raise


async def resumen(ahora: Optional[datetime] = None) -> Dict[str, Any]:
    ahora = ahora or datetime.now(timezone.utc)
    cols = ",".join(_CAMPOS_CALIFICACION)
    select_p = f"id,cliente_id,paso,opt_out,quiere_contacto_ejecutivo,ultimo_entrante_en,actualizado_en,pidio_ejecutivo_en,datos,{cols}"
    # 1) documentos vigentes (los «quitados» no cuentan)
    try:
        docs = await _leer("/Documento", {"select": "prospecto_id,tipo,creado_en,url_storage", "descartado_en": "is.null", "order": "id.asc"})
    except Exception as e:
        if not falta_columna_descartado(e):
            raise
        docs = await _leer("/Documento", {"select": "prospecto_id,tipo,creado_en,url_storage", "order": "id.asc"})
    docs_de: Dict[str, List[Dict[str, Any]]] = {}
    for d in docs:
        docs_de.setdefault(str(d.get("prospecto_id")), []).append(d)
    # 2) las conversaciones: las que tienen documentos y las que pidieron ejecutivo
    prospectos: Dict[str, Dict[str, Any]] = {}
    ids = sorted(docs_de)
    for i in range(0, len(ids), LOTE):
        for p in await _leer_prospectos({"id": f"in.({','.join(ids[i:i + LOTE])})"}, select_p):
            prospectos[str(p["id"])] = p
    for p in await _leer_prospectos({"quiere_contacto_ejecutivo": "is.true"}, select_p):
        prospectos[str(p["id"])] = p
    prospectos = {k: p for k, p in prospectos.items() if p.get("cliente_id") is not None}                   # sin cliente en el CRM nadie lo puede atender
    # 3) clientes, ejecutivos y proyectos
    clientes = {int(c["id"]): c for c in await _por_ids("/Cliente", "id", (p["cliente_id"] for p in prospectos.values()),
                                                       "id,Contacto,usuario_id,proyecto_id,estado_gestion,estado_gestion_en,temperatura,archivado")}
    usuarios = {str(u["id"]): u.get("nombre") or "Sin nombre" for u in await _leer("/Usuario", {"select": "id,nombre", "order": "id.asc"})}
    proyectos = {str(p["id"]): p.get("nombre") or "Sin proyecto" for p in await _leer("/Proyecto", {"select": "id,nombre", "order": "nombre.asc"})}
    # 4) lo que hizo el equipo
    ids_clientes = list(clientes)
    notas = [n for n in await _tabla_o_vacia("/NotaCliente", "cliente_id", ids_clientes, "cliente_id,creado_en,usuario_id") if n.get("usuario_id")]     # sin usuario = bot o sistema
    llamadas = await _tabla_o_vacia("/LlamadaCliente", "cliente_id", ids_clientes, "cliente_id,creado_en,resultado")
    cotizaciones = [c for c in await _tabla_o_vacia("/Cotizacion", "cliente_id", ids_clientes, "cliente_id,creado_en,usuario_id") if c.get("usuario_id")]
    eventos: Dict[int, List[Tuple[datetime, str]]] = {}
    sin_respuesta: Dict[int, List[datetime]] = {}
    for tabla, motivo, filtro in ((notas, "nota", None), (llamadas, "llamada", lambda f: f.get("resultado") == "contesto"), (cotizaciones, "cotización", None)):
        for f in tabla:
            t = _fecha(f.get("creado_en"))
            if t and (filtro is None or filtro(f)):
                eventos.setdefault(int(f["cliente_id"]), []).append((t, motivo))
    for f in llamadas:
        t = _fecha(f.get("creado_en"))
        if t and f.get("resultado") in ("no_contesto", "buzon"):
            sin_respuesta.setdefault(int(f["cliente_id"]), []).append(t)

    def fila(p: Dict[str, Any], c: Dict[str, Any], referencia: Optional[datetime], ds: List[Dict[str, Any]]) -> Dict[str, Any]:
        cid = int(c["id"])
        ev = list(eventos.get(cid, []))
        cambio = _fecha(c.get("estado_gestion_en"))
        if cambio and (c.get("estado_gestion") or "") not in ESTADOS_AUTOMATICOS:
            ev.append((cambio, "cambio de estado"))
        estado = c.get("estado_gestion") or None
        return {"cliente_id": cid, "cliente": c.get("Contacto") or "Cliente", "proyecto": proyectos.get(str(c.get("proyecto_id")), "Sin proyecto"),
                "ejecutivo": usuarios.get(str(c.get("usuario_id")), "Sin asignar"), "ejecutivo_id": str(c["usuario_id"]) if c.get("usuario_id") else None, "proyecto_id": str(c["proyecto_id"]) if c.get("proyecto_id") else None,
                "estado_gestion": estado, "cerrado": bool(c.get("archivado")) or estado in ESTADOS_CERRADOS, "temperatura": c.get("temperatura"),
                "documentos": calcular_documentos(ds, p), "ultimo_documento": _iso(max((t for t in (_fecha(d.get("creado_en")) for d in ds) if t), default=None)),
                "atencion": calcular_atencion(referencia, ev, sin_respuesta.get(cid, []), ahora)}

    con_docs, solicitan = [], []
    for pid, p in prospectos.items():
        c = clientes.get(int(p["cliente_id"]))
        if not c or c.get("archivado"):
            continue
        ds = docs_de.get(pid, [])
        if ds:
            ult = max((t for t in (_fecha(d.get("creado_en")) for d in ds) if t), default=None)
            con_docs.append(fila(p, c, ult, ds))
        if p.get("quiere_contacto_ejecutivo"):
            pidio = _fecha(p.get("pidio_ejecutivo_en")) or _fecha(p.get("ultimo_entrante_en")) or _fecha(p.get("actualizado_en"))
            f = fila(p, c, pidio, ds)
            f["pidio_en"] = _iso(pidio)
            f["pidio_en_aproximada"] = not p.get("pidio_ejecutivo_en")
            solicitan.append(f)
    def ordenar(filas: List[Dict[str, Any]], por_fecha: str) -> List[Dict[str, Any]]:
        """Primero los que nadie atendió, el que lleva más tiempo esperando arriba (rojos, luego amarillos, luego recientes); después los atendidos, lo más nuevo primero."""
        sin_atender = sorted((f for f in filas if f["atencion"]["estado"] != "atendido"), key=lambda f: -(f["atencion"]["horas"] or 0))
        atendidos = sorted((f for f in filas if f["atencion"]["estado"] == "atendido"), key=lambda f: f.get(por_fecha) or "", reverse=True)
        return sin_atender + atendidos

    con_docs, solicitan = ordenar(con_docs, "ultimo_documento"), ordenar(solicitan, "pidio_en")
    lista = lambda pares: [{"id": i, "nombre": n} for i, n in sorted(set(pares), key=lambda x: (x[1].lower(), str(x[0])))]
    return {"generado": _iso(ahora), "documentos": con_docs, "solicitan": solicitan, "ejecutivos": lista((f["ejecutivo_id"], f["ejecutivo"]) for f in con_docs + solicitan),
            "proyectos": lista((f["proyecto_id"], f["proyecto"]) for f in con_docs + solicitan), "fecha_exacta": any(p.get("pidio_ejecutivo_en") for p in prospectos.values())}
