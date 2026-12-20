"""Clientes que ya existen y vuelven a venir en una carga de Excel: ¿se pueden reasignar?

Reglas (ajustadas el 2026-11-26 tras reasignar 118 clientes que sus ejecutivos sí estaban trabajando):

* Solo administración (owner y administradores) reasigna. Si una persona que NO es de administración sube un cliente que ya existe, no se toca nada: se le dice que el cliente ya está asignado y que pida a
  administración revisar el caso (nunca se le dice a quién pertenece).
* **Nunca se reasigna** a un cliente en proceso avanzado o que ya compró (``ESTADOS_NO_REASIGNABLES``: Enviando docs, Enviar a evaluar, En evaluación, Aprobado, Cotización enviada y Compra).
* Un duplicado es reasignable ÚNICAMENTE si pasaron **7 días o más sin ningún cambio**: ni cambio de estado, ni nota de una persona, ni llamada, ni cotización, ni mensaje del cliente, ni WhatsApp enviado,
  ni reasignación reciente (tampoco cuenta como cambio una nota del sistema). Antes también se reasignaba al que seguía en «Sin contactar» o «sin conversación»: se quitó, porque muchos ejecutivos
  trabajan a sus clientes por teléfono o WhatsApp sin dejar rastro en el CRM, y esas dos razones los hacían parecer abandonados.
* Nunca se reasigna por sorpresa: la revisión previa del archivo muestra la LISTA completa (quién, con qué ejecutivo está, hace cuántos días sin cambios) y solo se reasigna si administración la confirma
  (``reasignar``). Sin confirmar, los duplicados se quedan con su ejecutivo.
* Al reasignarlo pasa a quien corresponda según la carga (la persona elegida o el reparto), vuelve a «Sin contactar» (con el reloj de atención en cero) y queda una nota del sistema con el ejecutivo anterior.
  Si el archivo lo trae en otro proyecto, el cliente pasa a ese proyecto (y pierde la tipología, que era del proyecto anterior).

Función de lectura (``evaluar``) y de escritura (``aplicar``) separadas: la revisión previa solo evalúa. Todo es de «mejor esfuerzo» con la base: un fallo se registra y la carga sigue.
"""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Optional

from app.clients.supabase import _supabase_request
from app.core.errors import mensaje_publico
from app.services.clientes_datos import ESTADOS_NO_REASIGNABLES

logger = logging.getLogger("wtsp_pita")

DIAS_SIN_CAMBIOS = 7
COLUMNAS_CLIENTE = "id,Telefono,usuario_id,proyecto_id,estado_gestion,estado_gestion_en,primer_wtsp_en,creado_en,asignado_en"
MENSAJE_YA_ASIGNADO = "Cliente ya asignado: solicita al administrador revisar el caso."
_LOTE = 80
_A_LA_VEZ = 5


def _fecha(v: Any) -> Optional[datetime]:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _lotes(ids: List[Any]) -> List[List[Any]]:
    return [ids[i:i + _LOTE] for i in range(0, len(ids), _LOTE)]


async def _leer(ruta: str, params: Dict[str, str]) -> List[Dict[str, Any]]:
    """Una lectura de apoyo: si falla se registra y se sigue sin ese dato (la regla queda conservadora: sin el dato no se cuenta como «sin movimiento»)."""
    try:
        return await _supabase_request("GET", ruta, params=params) or []
    except Exception as e:
        logger.warning("Duplicados | no se pudo leer %s (%s)", ruta, type(e).__name__)
        raise


async def _movimientos(ids: List[int], limite: datetime) -> Dict[str, Dict[Any, Any]]:
    """Por cliente: la última nota de una persona, cotización y llamada (desde ``limite``), si alguna vez hubo una llamada y el último mensaje del cliente."""
    ult: Dict[str, Dict[Any, Any]] = {"nota": {}, "cotizacion": {}, "llamada": {}, "llamada_alguna": {}, "mensaje": {}}
    desde = limite.isoformat()

    async def nota(lote):
        return await _leer("/NotaCliente", {"cliente_id": f"in.({','.join(map(str, lote))})", "creado_en": f"gte.{desde}", "or": "(autor_nombre.is.null,autor_nombre.neq.Sistema)",
                                             "select": "cliente_id,creado_en", "limit": "2000"})

    async def cotizacion(lote):
        return await _leer("/Cotizacion", {"cliente_id": f"in.({','.join(map(str, lote))})", "creado_en": f"gte.{desde}", "select": "cliente_id,creado_en", "limit": "2000"})

    async def llamada(lote):
        return await _leer("/LlamadaCliente", {"cliente_id": f"in.({','.join(map(str, lote))})", "select": "cliente_id,creado_en", "order": "creado_en.desc", "limit": "2000"})

    async def mensaje(lote):
        return await _leer("/Prospecto", {"cliente_id": f"in.({','.join(map(str, lote))})", "select": "cliente_id,ultimo_entrante_en", "limit": "2000"})

    cupo = asyncio.Semaphore(_A_LA_VEZ)

    async def correr(fn, lote):
        async with cupo:
            return await fn(lote)

    for clave, fn in (("nota", nota), ("cotizacion", cotizacion), ("llamada", llamada), ("mensaje", mensaje)):
        for filas in await asyncio.gather(*[correr(fn, l) for l in _lotes(ids)]):
            for f in filas:
                cid = f.get("cliente_id")
                t = _fecha(f.get("ultimo_entrante_en") if clave == "mensaje" else f.get("creado_en"))
                if t is None:
                    continue
                if t > ult[clave].get(cid, datetime.min.replace(tzinfo=timezone.utc)):
                    ult[clave][cid] = t
                if clave == "llamada":
                    ult["llamada_alguna"][cid] = True
    return ult


async def evaluar(clientes: List[Dict[str, Any]], ahora: Optional[datetime] = None) -> Dict[Any, Dict[str, Any]]:
    """Para cada cliente existente (filas con ``COLUMNAS_CLIENTE``): ``{"reasignable": bool, "razones": [...], "dias_sin_cambios": int|None, "ultimo_cambio": iso|None, "estado": str|None}``. Solo lee.
    Si una lectura de apoyo falla, ningún cliente se considera reasignable (no se mueve nada a ciegas)."""
    ahora = ahora or datetime.now(timezone.utc)
    limite = ahora - timedelta(days=DIAS_SIN_CAMBIOS)
    ids = [c["id"] for c in clientes if c.get("id") is not None]
    if not ids:
        return {}
    try:
        mov = await _movimientos(ids, limite)
    except Exception:
        return {c["id"]: {"reasignable": False, "razones": [], "dias_sin_cambios": None, "sin_datos": True} for c in clientes}
    salida: Dict[Any, Dict[str, Any]] = {}
    for c in clientes:
        cid = c["id"]
        fechas = [_fecha(c.get(k)) for k in ("creado_en", "asignado_en", "estado_gestion_en", "primer_wtsp_en")]
        fechas += [mov["nota"].get(cid), mov["cotizacion"].get(cid), mov["llamada"].get(cid), mov["mensaje"].get(cid)]
        ultima = max((f for f in fechas if f), default=None)
        dias = (ahora - ultima).days if ultima else None
        razones: List[str] = []
        protegido = c.get("estado_gestion") in ESTADOS_NO_REASIGNABLES          # en proceso avanzado o ya compró: no se reasigna (volvería a «Sin contactar»)
        if not protegido and ultima is not None and ultima <= limite:          # sin ninguna fecha no se puede comprobar que pasaron 7 días: en la duda, no se reasigna
            razones.append(f"sin cambios hace {dias} días")
        salida[cid] = {"reasignable": bool(razones), "razones": razones, "dias_sin_cambios": dias, "ultimo_cambio": ultima.isoformat() if ultima else None, "estado": c.get("estado_gestion") or ("primer_wtsp" if c.get("primer_wtsp_en") else "sin_contactar")}
        if protegido:
            salida[cid]["protegido"] = True
    return salida


def motivo_texto(v: Dict[str, Any]) -> str:
    return "; ".join(v.get("razones") or []) or "tuvo movimiento en los últimos 7 días"


async def aplicar(reasignaciones: List[Dict[str, Any]], lote_carga: str = "") -> Dict[str, Any]:
    """Escribe las reasignaciones: ``[{id, nuevo_usuario, proyecto_id (opcional), proyecto_anterior, anterior (nombre), motivo, nombre}]``. Devuelve ``{"hechas": [...], "fallidas": n}``."""
    if not reasignaciones:
        return {"hechas": [], "fallidas": 0}
    cupo = asyncio.Semaphore(_A_LA_VEZ)
    hechas: List[Dict[str, Any]] = []
    fallidas = 0

    async def una(r):
        # «Sin contactar» y el reloj de atención de cero: sin esto el aviso de «más de 24 h sin atender» no le serviría a quien lo recibe (exige que no haya WhatsApp enviado ni alerta previa)
        cambios: Dict[str, Any] = {"usuario_id": r["nuevo_usuario"], "estado_gestion": "sin_contactar", "primer_wtsp_en": None, "alerta_sin_atender_en": None}
        if r.get("proyecto_id") and str(r["proyecto_id"]) != str(r.get("proyecto_anterior")):
            cambios["proyecto_id"] = r["proyecto_id"]
            cambios["etapa_tipologia_id"] = None
        async with cupo:
            try:
                await _supabase_request("PATCH", "/Cliente", params={"id": f"eq.{r['id']}"}, json=cambios, extra_headers={"Prefer": "return=minimal"})
                return True
            except Exception as e:
                logger.warning("Duplicados | no se pudo reasignar al cliente %s (%s)", r.get("id"), mensaje_publico(e, "reasignar_duplicado"))
                return False

    for r, ok in zip(reasignaciones, await asyncio.gather(*[una(r) for r in reasignaciones])):
        if ok:
            hechas.append(r)
        else:
            fallidas += 1
    if hechas:
        try:
            await _supabase_request("POST", "/NotaCliente", json=[
                {"cliente_id": r["id"], "autor_nombre": "Sistema",
                 "texto": (f"Reasignado desde una carga de Excel ({r['motivo']}). " + (f"Estaba con {r['anterior']}." if r.get("anterior") else "No tenía ejecutivo."))[:1900]} for r in hechas],
                extra_headers={"Prefer": "return=minimal"})
        except Exception as e:
            logger.warning("Duplicados | no se pudieron dejar las notas de %d reasignaciones (%s)", len(hechas), type(e).__name__)
    return {"hechas": hechas, "fallidas": fallidas}


async def nombres_de_usuarios(ids: Iterable[Any]) -> Dict[str, str]:
    """Nombre de cada ejecutivo (para la nota: «estaba con…»). Si falla, sin nombres."""
    ids = [str(i) for i in dict.fromkeys(ids) if i]
    if not ids:
        return {}
    try:
        filas = await _supabase_request("GET", "/Usuario", params={"id": f"in.({','.join(ids)})", "select": "id,nombre"}) or []
        return {str(f["id"]): f.get("nombre") or "otra persona" for f in filas}
    except Exception as e:
        logger.warning("Duplicados | no se pudieron leer los nombres de los ejecutivos (%s)", type(e).__name__)
        return {}
