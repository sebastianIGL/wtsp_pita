"""Aviso cuando los archivos guardados (documentos, audios, fotos) se acercan al límite del plan (pedido del dueño, 2026-12-20).

Una vez al día, a las 10 de la mañana (hora de Chile), se suma lo que ocupan todos los buckets. Desde el 80 % del límite se avisa los lunes; desde el 95 %, todos los días. El aviso va por
WhatsApp y correo al owner y a administración. ``ALMACENAMIENTO_LIMITE_MB`` es el límite (1024 por defecto, el del plan gratuito de Supabase; 0 = apagado).
"""
import asyncio
import logging
from datetime import date, datetime
from html import escape
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.clients.gmail import _gmail_send
from app.clients.supabase import _supabase_request, _supabase_service_role_key, _supabase_url
from app.clients.whatsapp import send_whatsapp_template
from app.core.config import get_settings
from app.core.http import http_client
from app.core.utilidades import _normalize_phone

logger = logging.getLogger("wtsp_pita")

HORA_DE_REVISION = 10
PCT_AVISO, PCT_URGENTE = 80, 95
_ultima_revision: Optional[date] = None


async def _pedir(metodo: str, ruta: str, cuerpo: Optional[Dict[str, Any]] = None) -> Any:
    clave = _supabase_service_role_key()
    async with http_client(30) as cliente:
        r = await cliente.request(metodo, f"{_supabase_url().rstrip('/')}/storage/v1/{ruta}", headers={"Authorization": f"Bearer {clave}", "apikey": clave}, json=cuerpo)
        r.raise_for_status()
    return r.json()


async def _peso(bucket: str, carpeta: str, turnos: asyncio.Semaphore, nivel: int = 0) -> int:
    total, carpetas, desde, completa = 0, [], 0, True
    while completa:                                                   # la lista llega de a 1.000
        async with turnos:
            filas = await _pedir("POST", f"object/list/{bucket}", {"prefix": carpeta, "limit": 1000, "offset": desde})
        for f in filas:
            if f.get("id"):
                total += int((f.get("metadata") or {}).get("size") or 0)
            elif f.get("name") and nivel < 4:
                carpetas.append(f"{carpeta}/{f['name']}" if carpeta else f["name"])
        desde += len(filas)
        completa = len(filas) == 1000
    return total + sum(await asyncio.gather(*[_peso(bucket, c, turnos, nivel + 1) for c in carpetas]))


async def uso_por_bucket() -> Dict[str, int]:
    """``{bucket: bytes}`` de todo lo guardado."""
    turnos = asyncio.Semaphore(6)
    nombres = [b["name"] for b in await _pedir("GET", "bucket")]
    return dict(zip(nombres, await asyncio.gather(*[_peso(n, "", turnos) for n in nombres])))


def _mb(n: float) -> str:
    return f"{n:,.0f} MB".replace(",", ".")


def limite_mb() -> int:
    try:
        return max(int(str(get_settings().almacenamiento_limite_mb).strip()), 0)
    except ValueError:
        return 1024


async def _avisar(usado_mb: float, limite: int, por_bucket: Dict[str, int]) -> None:
    pct = usado_mb * 100 / limite
    resumen = f"Van {_mb(usado_mb)} de {_mb(limite)} ({pct:.0f} %)"
    personas = await _supabase_request("GET", "/Usuario", params={"rol": "in.(owner,administrador)", "estado": "eq.1", "select": "nombre,celular,correo"}) or []
    detalle = "".join(f"<li>{escape(n)}: {_mb(b / 1e6)}</li>" for n, b in sorted(por_bucket.items(), key=lambda x: -x[1]) if b)
    html = (f"<p><b>El almacenamiento de QuéSubsidio está quedando chico.</b></p><p>{resumen}.</p><ul>{detalle}</ul>"
            "<p>Opciones: borrar audios antiguos, reducir el tamaño de fotos y documentos, o pasar a un plan con más espacio en Supabase (Settings → Usage).</p>")
    remitente = get_settings().email_admin or ""
    for u in personas:
        celular = _normalize_phone(u.get("celular") or "")
        if celular:
            try:
                await send_whatsapp_template(to=celular, template_name=get_settings().template_recordatorio_wa, language_code="es_CL",
                                             body_text_params=["Almacenamiento de archivos", resumen + ": hay que revisarlo", "Sistema"])
            except Exception as e:
                logger.warning("Almacenamiento | no se pudo avisar por WhatsApp (%s)", type(e).__name__)
    correos = [u["correo"] for u in personas if "@" in str(u.get("correo") or "")]
    if correos and "@" in remitente and get_settings().google_service_account_json:
        try:
            await _gmail_send(from_addr=remitente, to=correos, subject=f"Almacenamiento al {pct:.0f} % — QuéSubsidio", html=html)
        except Exception as e:
            logger.warning("Almacenamiento | no se pudo avisar por correo (%s)", type(e).__name__)


async def revisar(ahora: Optional[datetime] = None) -> bool:
    """Revisa una vez al día y avisa si corresponde. Devuelve si avisó."""
    global _ultima_revision
    local = (ahora or datetime.now(ZoneInfo("America/Santiago"))).astimezone(ZoneInfo("America/Santiago"))
    limite = limite_mb()
    if not limite or local.hour != HORA_DE_REVISION or _ultima_revision == local.date():
        return False
    _ultima_revision = local.date()
    por_bucket = await uso_por_bucket()
    usado = sum(por_bucket.values()) / 1e6
    pct = usado * 100 / limite
    logger.info("Almacenamiento: %s de %s", _mb(usado), _mb(limite))
    if pct >= PCT_URGENTE or (pct >= PCT_AVISO and local.weekday() == 0):
        await _avisar(usado, limite, por_bucket)
        return True
    return False
