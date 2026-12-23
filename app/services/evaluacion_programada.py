"""Evaluación programada: dejar lista la evaluación y que el correo a los ejecutivos bancarios salga a una hora laboral.

Quien prepara la evaluación puede elegir «Enviar ahora», «Enviar en horario laboral» (sale en cuanto abre la próxima ventana: lunes a viernes de 9:00 a 19:00, hora de Chile; si ya estamos dentro, sale al
tiro) o una fecha y hora dentro de esa misma ventana. La fila queda en ``EvaluacionProgramada`` y cada minuto un ciclo manda las que ya llegaron, igual que si la persona hubiera apretado «Enviar a evaluar»
(mismo correo, mismos adjuntos, el cliente pasa a «En evaluación»), a nombre de quien la programó.

Cuidados: una sola programación pendiente por cliente (programar de nuevo reemplaza la anterior); se reclama la fila antes de enviar (nunca sale dos veces, aunque haya más de una instancia); si al llegar la
hora falta algo (por ejemplo se borró el ahorro o la tipología) no se envía, queda en «error» con el motivo, una nota en el cliente y a la vista en la pantalla de evaluación; si el servidor estuvo caído más de 24 h
el envío se descarta en vez de salir tarde. No considera feriados. Si la tabla aún no existe (falta el SQL) la pantalla lo dice y el ciclo lo registra y espera cada vez más.
"""
import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx

from app.clients.supabase import _supabase_request
from app.core.errors import AppError, mensaje_publico
from app.services import clientes_datos as cd
from app.services.evaluacion_email import _enviar_email_evaluacion

logger = logging.getLogger("wtsp_pita")

TZ = ZoneInfo("America/Santiago")
HORA_INICIO, HORA_FIN = 9, 19              # lunes a viernes; las 19:00 ya no entran
ATRASO_MAXIMO = timedelta(hours=24)
MARGEN = timedelta(seconds=60)             # una hora «de ahora» (o ya pasada) se envía al tiro en vez de programarse
INTERVALO_S = 60
INICIO_S = 100
ESPERA_MAX_ERROR_S = 1800
TOPE_POR_CICLO = 10
_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HORA = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
MENSAJE_SIN_TABLA = "La programación de envíos aún no está activada. Avisa al equipo de TI."
MENSAJE_VENTANA = "Elige un día hábil (lunes a viernes) entre las 9:00 y las 19:00, hora de Chile."


def en_horario_laboral(t: datetime) -> bool:
    local = t.astimezone(TZ)
    return local.weekday() < 5 and HORA_INICIO <= local.hour < HORA_FIN


def proxima_apertura(ahora: datetime) -> datetime:
    """El mismo instante si ya estamos en horario laboral; si no, las 9:00 (Chile) del próximo día hábil."""
    if en_horario_laboral(ahora):
        return ahora
    local = ahora.astimezone(TZ)
    dia = local.date() if (local.weekday() < 5 and local.hour < HORA_INICIO) else local.date() + timedelta(days=1)
    while dia.weekday() >= 5:
        dia += timedelta(days=1)
    return datetime(dia.year, dia.month, dia.day, HORA_INICIO, 0, tzinfo=TZ)


def momento_elegido(fecha: Any, hora: Any, ahora: datetime) -> datetime:
    """La fecha y hora que eligió la persona (hora de Chile). ``AppError`` 400 si no son válidas, ya pasaron o caen fuera del horario laboral."""
    if not (isinstance(fecha, str) and _FECHA.match(fecha) and isinstance(hora, str) and _HORA.match(hora)):
        raise AppError("Elige la fecha y la hora del envío.", 400)
    try:
        t = datetime.fromisoformat(f"{fecha}T{hora}:00").replace(tzinfo=TZ)
    except ValueError:
        raise AppError("Elige la fecha y la hora del envío.", 400)
    if t <= ahora - MARGEN:
        raise AppError("Esa hora ya pasó. Elige una hora futura.", 400)
    if not en_horario_laboral(t):
        raise AppError(MENSAJE_VENTANA, 400)
    return t


def texto_momento(t: datetime) -> str:
    l = t.astimezone(TZ)
    return f"{_DIAS[l.weekday()]} {l.day} de {_MESES[l.month - 1]} a las {l:%H:%M}"


def _sin_tabla(e: Exception) -> bool:
    return isinstance(e, httpx.HTTPStatusError) and e.response is not None and e.response.status_code in (400, 404)


async def validar(cliente_id: int, ejecutivos: Optional[List[str]]) -> None:
    """Lo mismo que exige el envío, antes de programarlo: ahorro, tipología y etapa del cliente, y al menos un destinatario."""
    clientes = await _supabase_request("GET", "/Cliente", params={"id": f"eq.{cliente_id}", "select": "ahorro_uf,etapa_tipologia_id,Rut", "limit": "1"}) or []
    if not clientes:
        raise AppError("El cliente no existe.", 404)
    if not str(clientes[0].get("Rut") or "").strip():
        raise AppError("Falta el RUT del cliente: el RUT es un dato obligatorio. Agrégalo en «Editar cliente» antes de enviar la evaluación.", 400)
    if clientes[0].get("ahorro_uf") is None:
        raise AppError("El campo 'Ahorro (UF)' es requerido para enviar la evaluación. Por favor agrégalo en los datos del cliente.", 400)
    if not clientes[0].get("etapa_tipologia_id"):
        raise AppError("El cliente no tiene tipología y etapa asignada. Edítalo y selecciona la tipología y etapa antes de enviar la evaluación.", 400)
    if not ejecutivos:
        disponibles = await _supabase_request("GET", "/EjecutivoBancario", params={"disponible": "eq.true", "select": "email"}) or []
        if not any(e.get("email") for e in disponibles):
            raise AppError("No hay ejecutivos disponibles con email configurado", 400)


async def cancelar(cliente_id: int) -> None:
    await _supabase_request("PATCH", "/EvaluacionProgramada", params={"cliente_id": f"eq.{cliente_id}", "estado": "eq.pendiente"}, json={"estado": "cancelada"})


async def programar(cliente_id: int, usuario_id: str, enviar_en: datetime, ejecutivos: Optional[List[str]], nota: Optional[str]) -> Dict[str, Any]:
    """Guarda la programación; la pendiente anterior de ese cliente queda cancelada."""
    try:
        await cancelar(cliente_id)
        filas = await _supabase_request("POST", "/EvaluacionProgramada", json={
            "cliente_id": cliente_id, "usuario_id": usuario_id, "enviar_en": enviar_en.astimezone(timezone.utc).isoformat(), "estado": "pendiente",
            "ejecutivos": [e for e in (ejecutivos or []) if isinstance(e, str) and "@" in e][:20], "nota": (nota or None)},
            extra_headers={"Prefer": "return=representation"}) or []
    except Exception as e:
        if _sin_tabla(e):
            raise AppError(MENSAJE_SIN_TABLA, 503)
        raise
    return filas[0] if filas else {}


async def estado_de(cliente_id: int) -> Dict[str, Any]:
    """Para la pantalla de evaluación: la programación pendiente (o el último error) de ese cliente y si la función está disponible."""
    try:
        filas = await _supabase_request("GET", "/EvaluacionProgramada", params={
            "cliente_id": f"eq.{cliente_id}", "estado": "in.(pendiente,error)", "select": "id,enviar_en,estado,detalle,creado_en", "order": "creado_en.desc", "limit": "1"}) or []
    except Exception as e:
        if _sin_tabla(e):
            return {"disponible": False, "programada": None, "error": None}
        raise
    fila = filas[0] if filas else None
    if fila and fila["estado"] == "pendiente":
        return {"disponible": True, "programada": {"id": fila["id"], "enviar_en": fila["enviar_en"], "texto": texto_momento(_fecha(fila["enviar_en"]) or datetime.now(timezone.utc))}, "error": None}
    return {"disponible": True, "programada": None, "error": (fila or {}).get("detalle")}


def _fecha(v: Any) -> Optional[datetime]:
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


async def _enviar(fila: Dict[str, Any]) -> None:
    usuarios = await _supabase_request("GET", "/Usuario", params={"id": f"eq.{fila['usuario_id']}", "select": "id,nombre,correo,email_alias,rol,estado", "limit": "1"}) or []
    usuario = usuarios[0] if usuarios else None
    resultado = await _enviar_email_evaluacion(fila["cliente_id"], usuario=usuario, ejecutivos_emails=fila.get("ejecutivos") or None, nota=fila.get("nota"))
    await cd.marcar_en_evaluacion(fila["cliente_id"])
    quien = (usuario or {}).get("nombre") or "un ejecutivo"
    await cd.nota_del_sistema(fila["cliente_id"], f"Evaluación enviada automáticamente en horario laboral (la dejó programada {quien}).", autor="Sistema")
    await _supabase_request("PATCH", "/EvaluacionProgramada", params={"id": f"eq.{fila['id']}"},
                            json={"estado": "enviada", "enviada_en": datetime.now(timezone.utc).isoformat(), "detalle": ("Enviada a " + ", ".join(resultado.get("enviado_a") or []))[:500]})


async def ciclo(ahora: Optional[datetime] = None) -> Dict[str, int]:
    """Manda las evaluaciones que ya llegaron. Devuelve cuántas salieron, fallaron y se descartaron por atrasadas."""
    ahora = ahora or datetime.now(timezone.utc)
    resultado = {"enviadas": 0, "fallidas": 0, "vencidas": 0}
    pendientes = await _supabase_request("GET", "/EvaluacionProgramada", params={
        "estado": "eq.pendiente", "enviar_en": f"lte.{ahora.isoformat()}", "select": "id,cliente_id,usuario_id,enviar_en,ejecutivos,nota", "order": "enviar_en.asc", "limit": str(TOPE_POR_CICLO)}) or []
    for fila in pendientes:
        try:
            programado = _fecha(fila["enviar_en"]) or ahora
            nuevo = "vencida" if ahora - programado > ATRASO_MAXIMO else "enviando"
            reclamada = await _supabase_request("PATCH", "/EvaluacionProgramada", params={"id": f"eq.{fila['id']}", "estado": "eq.pendiente"},
                                                json={"estado": nuevo}, extra_headers={"Prefer": "return=representation"}) or []
            if not reclamada:
                continue                                     # otro ciclo (u otra instancia) ya se la llevó
            if nuevo == "vencida":
                resultado["vencidas"] += 1
                await cd.nota_del_sistema(fila["cliente_id"], "La evaluación programada no se envió: el sistema estuvo detenido más de 24 horas. Vuelve a enviarla.", autor="Sistema")
                continue
            try:
                await _enviar(fila)
                resultado["enviadas"] += 1
            except Exception as e:
                resultado["fallidas"] += 1
                motivo = mensaje_publico(e, "evaluacion_programada")[:480]
                logger.warning("Evaluación programada | no se pudo enviar la del cliente %s (%s)", fila.get("cliente_id"), type(e).__name__)
                await _supabase_request("PATCH", "/EvaluacionProgramada", params={"id": f"eq.{fila['id']}"}, json={"estado": "error", "detalle": motivo})
                await cd.nota_del_sistema(fila["cliente_id"], f"No se pudo enviar la evaluación programada: {motivo}", autor="Sistema")
        except Exception as e:
            resultado["fallidas"] += 1
            logger.warning("Evaluación programada | falló una programación (%s)", type(e).__name__)
    return resultado


async def bucle_evaluaciones() -> None:
    """Cada minuto manda las evaluaciones programadas que llegaron. Si la base falla (por ejemplo, falta la tabla) lo registra y espera cada vez más."""
    await asyncio.sleep(INICIO_S)
    fallos = 0
    while True:
        espera = INTERVALO_S
        try:
            await ciclo()
            fallos = 0
        except Exception as e:
            fallos += 1
            espera = min(INTERVALO_S * 2 ** fallos, ESPERA_MAX_ERROR_S)
            logger.warning("Evaluación programada | no se pudo hacer el ciclo (falla %d, se reintenta en %d s): %s", fallos, espera, type(e).__name__)
        await asyncio.sleep(espera)
