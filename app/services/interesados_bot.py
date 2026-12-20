"""Que el equipo se entere de quien muestra interés en el chat (revisión de conversaciones pedida por el dueño, 2026-12-20).

  · Aviso cuando el cliente muestra interés, pide que lo llamen o el bot le promete contacto (y queda en «Solicitan ejecutivo»).
  · Aviso si mostró interés y dejó de responder, o si escribió y nadie le contestó.
  · Quien escribe por su cuenta queda con ficha en el CRM y alguien a cargo.
  · Si el cliente manda un audio (el bot no puede escucharlo), se le avisa al ejecutivo.
  · No se conversa con los contestadores automáticos de otras empresas.
  · El texto sale con el formato de WhatsApp (sin «**» a la vista).

Las reglas de detección son funciones puras sobre el texto. Se apaga sin publicar código con ``AVISOS_INTERES=false`` (avisos) o ``CREAR_FICHA_CHAT=false`` (fichas).
"""
import asyncio
import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from app.clients.supabase import _supabase_request
from app.clients.whatsapp import send_whatsapp_template
from app.core.config import get_settings
from app.core.utilidades import _normalize_phone
from app.services import almacenamiento
from app.services.audios import guardar_audio
from app.services.avisos import _notificar_ejecutivo_wa
from app.services.clientes_datos import nota_del_sistema
from app.services.horarios import _dentro_horario_avisos
from app.services.mensajes import insertar_mensaje
from app.services.webhook_entrada import _lanzar

logger = logging.getLogger("wtsp_pita")

CONTACTO = "necesita_ayuda"                                            # el aviso urgente de siempre (entra en la cola persistente)
TEXTO_INTERES = "Mostró interés: conviene contactarlo"
TEXTO_SILENCIO = "Mostró interés y dejó de responder"
TEXTO_SIN_RESPUESTA = "Escribió y el bot no le respondió"
TEXTO_AUDIO = "Envió un audio: contáctalo"
MENSAJE_AUDIO = "[AUDIO] El cliente envió un audio"
HORAS_REPETIR_AUDIO = 24
HORAS_REPETIR_CONTACTO = 24
HORAS_SILENCIO, HORAS_SILENCIO_MAX = 24, 72
MINUTOS_SIN_RESPUESTA = 30
TOPE_POR_VUELTA = 20
PASOS_QUE_AVANZAN = frozenset({"SUBSIDIO", "INICIO", "ENTREGA", "DOCUMENTACION"})
PASOS_CON_DOCUMENTOS = frozenset({"DOCUMENTACION", "ESPERA_DOCS", "DOCS_RECIBIDOS"})          # esos ya avisan por los documentos
PASOS_CERRADOS = frozenset({"NO_INTERESADO", "NO_CALIFICA"})
ESTADOS_SIN_TOMAR = (None, "", "sin_contactar", "primer_wtsp", "interesado", "enviando_docs")  # si una persona ya lo movió más, no se insiste


# ── Detección (puras) ────────────────────────────────────────────────────────
def _plano(t: Optional[str]) -> str:
    return " ".join(unicodedata.normalize("NFKD", (t or "").lower()).encode("ascii", "ignore").decode().split())


_RECHAZO = re.compile(r"\bno (me )?(interesa|quiero|gracias)\b|\bya no (me interesa|quiero|estoy)\b|\bno estoy interesad|\bdejen? de (escribir|molestar)|\bno (me )?(escriban|llamen)\b|^(baja|stop)$")
_INTERES = re.compile(r"\b(me interesa|estoy interesad[oa]|me gustaria|quiero (saber|ver|avanzar|postular|comprar|cotizar|mas)|quisiera|cuanto (sale|vale|cuesta|es|seria)|precios?|valor(es)?|cotiza\w*|tipologias?|dormitorios?|metros|m2|donde (esta|queda|es)|ubicacion|fecha de entrega|cuando (entregan|es la entrega)|visitar|sala de ventas|piloto|requisitos?|como (califico|postulo|puedo)|ahorro|dividendo|credito|estacionamiento|bodega|mas informacion|mas info)\b")
_PIDE = re.compile(r"\b(llamenme|llamame|contactenme|contactame|me (pueden?|podria[ns]?) (llamar|contactar)|(quiero|necesito|puedo) (hablar|que me llamen)|hablar con (una persona|alguien|un ejecutivo|una ejecutiva|un asesor)|(aun |todavia )?no me (han )?(llamad\w*|llaman)\b|cuando me (llaman|van a llamar)\b|la podria llamar)|^(ejecutiv[oa]|asesor[a]?)[.! ]*$")
# Solo afirmaciones («te contactará»): «¿te gustaría que un ejecutivo te contacte?» es una pregunta, no una promesa
_PROMESA = re.compile(r"(ejecutiv[oa]|asesor[a]?|equipo)[^.!?]{0,45}(te (va a (contactar|llamar|escribir)|van a (contactar|llamar|escribir)|contactara\w*|contacta\b|llamara\w*|escribira\w*)|se (va a (poner|comunicar|contactar)|pondra\w*|comunicara\w*|contactara\w*))|\b(te|se) (contactara\w*|llamara\w*|comunicara\w*)[^.!?]{0,35}ejecutiv|\bte (contactaremos|llamaremos)\b|voy a escalar|le (aviso|avisare|comento|voy a avisar) a(l| un[a]?) ejecutiv")
_CONTESTADOR = re.compile(r"gracias por (comunicarte|comunicarse|escribirnos|contactarnos|contactarte) (con|a)\b|\bbienvenid[oa](\(a\))?[,!. ].{0,40}\b(soy|somos)\b|en este momento no (estamos|podemos)|(fuera de|nuestro) horario de atencion|te responderemos|responderemos (a la brevedad|en cuanto|pronto)|mensaje automatico|en que (puedo|podemos) ayudarte\?.{0,20}(1|opcion)")


def rechaza(texto: str) -> bool:
    return bool(_RECHAZO.search(_plano(texto)))


def muestra_interes(texto: str) -> bool:
    return not rechaza(texto) and bool(_INTERES.search(_plano(texto)))


def pide_persona(texto: str) -> bool:
    return not rechaza(texto) and bool(_PIDE.search(_plano(texto)))


def promete_contacto(respuesta: str) -> bool:
    return bool(_PROMESA.search(_plano(respuesta)))


def es_contestador(texto: str, historial: Optional[List[Dict[str, Any]]] = None) -> bool:
    """¿Es la respuesta automática de otra empresa? Por sus frases, o porque el mismo texto largo ya llegó antes."""
    t = _plano(texto)
    if _CONTESTADOR.search(t):
        return True
    return len(t) > 40 and sum(1 for m in historial or [] if m.get("direccion") == "entrante" and _plano(m.get("texto")) == t) >= 2


def formato_whatsapp(texto: str) -> str:
    """WhatsApp marca la negrita con UN asterisco y no entiende títulos con «#»."""
    t = re.sub(r"\*\*(.+?)\*\*", r"*\1*", texto or "", flags=re.S)
    t = re.sub(r"(?m)^\s{0,3}#{1,6}\s+\*?(.+?)\*?\s*$", r"*\1*", t)
    return t.replace("**", "*")


def _fecha(v: Any) -> Optional[datetime]:
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def senales(prospecto: Dict[str, Any], texto: str, respuesta: str, extraidos: Dict[str, Any], siguiente_paso: Optional[str], ahora: Optional[datetime] = None) -> Tuple[Dict[str, Any], List[str]]:
    """``(datos a guardar, avisos a enviar)`` según lo que pasó en este turno. Función pura."""
    ahora = ahora or datetime.now(timezone.utc)
    blob = prospecto.get("datos") if isinstance(prospecto.get("datos"), dict) else {}
    paso = prospecto.get("paso") or ""
    guardar: Dict[str, Any] = {}
    avisos: List[str] = []
    contacto = bool(extraidos.get("quiere_contacto_ejecutivo")) or pide_persona(texto) or promete_contacto(respuesta)
    if siguiente_paso in PASOS_CERRADOS or rechaza(texto):
        return guardar, ([CONTACTO] if extraidos.get("quiere_contacto_ejecutivo") else [])
    if contacto:
        guardar["quiere_contacto_ejecutivo"] = True
        ultimo = _fecha(blob.get("aviso_contacto_en"))
        if not ultimo or ahora - ultimo >= timedelta(hours=HORAS_REPETIR_CONTACTO):
            avisos.append(CONTACTO)
            guardar["aviso_contacto_en"] = ahora.isoformat()
    if muestra_interes(texto) or (siguiente_paso in PASOS_QUE_AVANZAN):
        guardar["interes_en"] = ahora.isoformat()
        if not contacto and not blob.get("aviso_interes_en") and not prospecto.get("quiere_contacto_ejecutivo") and paso not in PASOS_CON_DOCUMENTOS:
            avisos.append(TEXTO_INTERES)
            guardar["aviso_interes_en"] = ahora.isoformat()
    return guardar, avisos


# ── Acciones ────────────────────────────────────────────────────────────────
async def _administradores() -> List[Dict[str, Any]]:
    filas = await _supabase_request("GET", "/Usuario", params={"rol": "in.(owner,administrador)", "estado": "eq.1", "select": "id,rol,celular"}) or []
    return sorted(filas, key=lambda u: u.get("rol") != "owner")


async def avisar_equipo(cliente_id: int, nombre: str, accion: str) -> None:
    """Avisa al ejecutivo asignado; si no hay o no tiene celular, a administración. Nunca lanza."""
    if not get_settings().avisos_interes:
        return
    try:
        r = await _notificar_ejecutivo_wa(cliente_id=cliente_id, nombre_cliente=nombre, accion=accion)
        if (r or {}).get("ok") or not re.search(r"sin ejecutivo|sin celular|no encontrado", str((r or {}).get("motivo") or "")):
            return
        filas = await _supabase_request("GET", "/Cliente", params={"id": f"eq.{cliente_id}", "select": "Proyecto(nombre)", "limit": "1"}) or []
        proyecto = ((filas[0] if filas else {}).get("Proyecto") or {}).get("nombre") or "Sin proyecto"
        for u in await _administradores():
            celular = _normalize_phone(u.get("celular") or "")
            if celular:
                await send_whatsapp_template(to=celular, template_name=get_settings().template_recordatorio_wa, language_code="es_CL",
                                             body_text_params=[nombre, TEXTO_INTERES if accion == CONTACTO else accion, proyecto])
                return
    except Exception as e:
        logger.warning("Interesados | no se pudo avisar del cliente %s (%s)", cliente_id, type(e).__name__)


async def _destino_de_fichas() -> Optional[str]:
    """A quién quedan las fichas de quien escribe por su cuenta: ``CHAT_ASIGNAR_A`` o, si no está, el owner (él las deriva)."""
    fijo = (get_settings().chat_asignar_a or "").strip()
    if fijo:
        return fijo
    jefes = await _administradores()
    return jefes[0]["id"] if jefes else None


_PRIVADO = re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[\dkK]\b|[\w.+-]+@[\w-]+\.[\w.]+|\d[\d .-]{7,}\d")


def _recortar(texto: Any, largo: int = 140) -> str:
    """Una línea corta, sin RUT, correos ni teléfonos (la nota la lee todo el equipo)."""
    t = " ".join(str(texto or "").split())
    t = _PRIVADO.sub("[dato]", t)
    return t[:largo] + ("…" if len(t) > largo else "")


def nota_de_ficha(primer_texto: Optional[str], cuando: datetime, referral: Optional[Dict[str, Any]] = None) -> str:
    """La nota que queda en la ficha creada por el sistema: cuándo escribió, qué dijo y, si vino de un anuncio de Meta, de cuál. Sin eso, nadie sabe de dónde sacó el número del bot (pedido del dueño, 2026-12-20)."""
    fecha = cuando.astimezone(ZoneInfo("America/Santiago")).strftime("%d/%m/%Y")
    partes = [f"Ficha creada por el sistema: esta persona escribió al bot por su cuenta el {fecha} y no estaba registrada."]
    ref = referral if isinstance(referral, dict) else {}
    if ref:
        titulo, enlace = _recortar(ref.get("headline") or ref.get("body"), 100), str(ref.get("source_url") or "")[:200]
        partes.append("Llegó desde un anuncio de Meta" + (f": «{titulo}»" if titulo else "") + (f" ({enlace})" if enlace else "") + ".")
    else:
        partes.append("No sabemos cómo consiguió el número del bot: pregúntale de dónde lo sacó (anuncio, Instagram, una persona, la web…) y anótalo como origen de la ficha.")
    if primer_texto and _recortar(primer_texto):
        partes.append(f"Primer mensaje: «{_recortar(primer_texto)}».")
    return " ".join(partes)


async def asegurar_ficha(prospecto: Dict[str, Any], telefono: str, nombre_perfil: Optional[str], primer_texto: Optional[str] = None, cuando: Optional[datetime] = None,
                         referral: Optional[Dict[str, Any]] = None, estado: str = "sin_contactar") -> Optional[int]:
    """Si la conversación no está unida a un cliente: la une al que ya tenga ese teléfono o crea su ficha (con una nota de cuándo escribió, qué dijo y de qué anuncio vino, si vino de uno).
    Devuelve el id (o ``None``). Nunca lanza."""
    try:
        if prospecto.get("cliente_id"):
            return prospecto["cliente_id"]
        tel = _normalize_phone(telefono)
        variantes = [tel, "+" + tel] + ([tel[2:]] if tel.startswith("56") and len(tel) == 11 else [])
        filas = await _supabase_request("GET", "/Cliente", params={"Telefono": f"in.({','.join(variantes)})", "select": "id,proyecto_id", "order": "id.desc", "limit": "1"}) or []
        cambios: Dict[str, Any] = {}
        if filas:
            cliente_id = filas[0]["id"]
            if filas[0].get("proyecto_id") and not prospecto.get("proyecto_id"):
                cambios["proyecto_id"] = filas[0]["proyecto_id"]
        else:
            if not get_settings().crear_ficha_chat:
                return None
            nombre = " ".join(str(nombre_perfil or prospecto.get("nombre") or "").split())[:80] or "Cliente de WhatsApp"
            ficha = {"Contacto": nombre, "Rut": "", "Telefono": tel, "usuario_id": await _destino_de_fichas(), "proyecto_id": prospecto.get("proyecto_id"),
                     "fuente": "meta_ads" if referral else "chatbot", "medio": "whatsapp", "estado_gestion": estado, "wtsp_habilitado": True, "primer mensaje": True}
            creado = await _supabase_request("POST", "/Cliente", json={k: v for k, v in ficha.items() if v is not None}, extra_headers={"Prefer": "return=representation"})
            cliente_id = (creado[0] if isinstance(creado, list) else creado)["id"]
            await nota_del_sistema(cliente_id, nota_de_ficha(primer_texto, cuando or datetime.now(timezone.utc), referral), autor="Sistema")
            if not prospecto.get("nombre") and nombre_perfil:
                cambios["nombre"] = nombre
        await _supabase_request("PATCH", "/Prospecto", params={"id": f"eq.{prospecto['id']}"}, json={"cliente_id": cliente_id, **cambios}, extra_headers={"Prefer": "return=minimal"})
        prospecto.update({"cliente_id": cliente_id, **cambios})
        return cliente_id
    except Exception as e:
        logger.warning("Interesados | no se pudo crear o unir la ficha (%s)", type(e).__name__)
        return None


async def atender_audio(msg: Dict[str, Any], prospecto: Optional[Dict[str, Any]]) -> None:
    """El cliente mandó un audio: queda anotado y guardado en la conversación, y se avisa al ejecutivo (una vez cada 24 h, aunque mande varios). Al cliente no se le responde."""
    if not prospecto or not prospecto.get("id"):
        return
    cliente_id = prospecto.get("cliente_id")
    if not await insertar_mensaje(prospecto_id=prospecto["id"], direccion="entrante", text=MENSAJE_AUDIO, wa_message_id=msg.get("id"), cliente_id=cliente_id):
        return                                                                    # Meta lo repitió
    await guardar_audio(msg, prospecto["id"])
    ahora = datetime.now(timezone.utc)
    cambios: Dict[str, Any] = {"ultimo_entrante_en": ahora.isoformat()}           # cuenta como que escribió (ventana de 24 h de WhatsApp)
    blob = prospecto.get("datos") if isinstance(prospecto.get("datos"), dict) else {}
    ultimo = _fecha(blob.get("aviso_audio_en"))
    avisar = bool(cliente_id) and not prospecto.get("opt_out") and get_settings().avisos_interes and (not ultimo or ahora - ultimo >= timedelta(hours=HORAS_REPETIR_AUDIO))
    if avisar:
        cambios["datos"] = {**blob, "aviso_audio_en": ahora.isoformat()}
    await _supabase_request("PATCH", "/Prospecto", params={"id": f"eq.{prospecto['id']}"}, json=cambios, extra_headers={"Prefer": "return=minimal"})
    if avisar:
        _lanzar(avisar_equipo(cliente_id, prospecto.get("nombre") or prospecto.get("telefono_e164") or "Cliente", TEXTO_AUDIO))


# ── Vuelta periódica: dejó de responder / nadie le respondió ───────────────────
async def _marcar(prospecto: Dict[str, Any], clave: str, ahora: datetime) -> None:
    datos = {**(prospecto.get("datos") or {}), clave: ahora.isoformat()}
    await _supabase_request("PATCH", "/Prospecto", params={"id": f"eq.{prospecto['id']}"}, json={"datos": datos}, extra_headers={"Prefer": "return=minimal"})


async def _libre(cliente_id: int) -> bool:
    """¿Sigue sin que una persona lo haya tomado? (en un estado que también pone el sistema)."""
    filas = await _supabase_request("GET", "/Cliente", params={"id": f"eq.{cliente_id}", "select": "estado_gestion,archivado", "limit": "1"}) or []
    return bool(filas) and not filas[0].get("archivado") and filas[0].get("estado_gestion") in ESTADOS_SIN_TOMAR


async def revisar_silencios(ahora: Optional[datetime] = None) -> int:
    """Una vez por cliente: avisa de quien mostró interés (desde que existe esta regla) y lleva entre 24 y 72 h sin escribir, y de quien escribió hace rato y no tuvo respuesta."""
    ahora = ahora or datetime.now(timezone.utc)
    if not get_settings().avisos_interes or not _dentro_horario_avisos():
        return 0
    iso = lambda h=0, m=0: (ahora - timedelta(hours=h, minutes=m)).isoformat()
    columnas = "id,nombre,cliente_id,paso,opt_out,quiere_contacto_ejecutivo,datos"
    callados = await _supabase_request("GET", "/Prospecto", params=[
        ("datos->>interes_en", "not.is.null"), ("datos->>aviso_silencio_en", "is.null"), ("cliente_id", "not.is.null"),
        ("ultimo_entrante_en", f"lt.{iso(HORAS_SILENCIO)}"), ("ultimo_entrante_en", f"gte.{iso(HORAS_SILENCIO_MAX)}"),
        ("select", columnas), ("order", "ultimo_entrante_en.asc"), ("limit", str(TOPE_POR_VUELTA))]) or []
    sin_respuesta = await _supabase_request("GET", "/Prospecto", params=[
        ("pendiente_respuesta", "is.true"), ("datos->>aviso_sin_respuesta_en", "is.null"), ("cliente_id", "not.is.null"),
        ("ultimo_entrante_en", f"lt.{iso(m=MINUTOS_SIN_RESPUESTA)}"), ("ultimo_entrante_en", f"gte.{iso(HORAS_SILENCIO)}"),
        ("select", columnas), ("order", "ultimo_entrante_en.asc"), ("limit", str(TOPE_POR_VUELTA))]) or []
    hechos = 0
    for lista, clave, texto in ((callados, "aviso_silencio_en", TEXTO_SILENCIO), (sin_respuesta, "aviso_sin_respuesta_en", TEXTO_SIN_RESPUESTA)):
        for p in lista:
            try:
                if p.get("opt_out") or p.get("paso") in PASOS_CERRADOS or p.get("paso") == "DOCS_RECIBIDOS":
                    continue
                if clave == "aviso_silencio_en" and (p.get("quiere_contacto_ejecutivo") or not await _libre(p["cliente_id"])):
                    continue
                await _marcar(p, clave, ahora)                                   # primero se anota: un fallo posterior no repite el aviso
                await avisar_equipo(p["cliente_id"], p.get("nombre") or "Cliente", texto)
                hechos += 1
            except Exception as e:
                logger.warning("Interesados | no se pudo revisar el silencio del prospecto %s (%s)", p.get("id"), type(e).__name__)
    return hechos


async def bucle_interesados() -> None:
    await asyncio.sleep(90)
    while True:
        try:
            await revisar_silencios()
        except Exception:
            logger.exception("Interesados | error en la vuelta periódica")
        try:
            await almacenamiento.revisar()                       # una vez al día: aviso si el almacenamiento se acerca al límite
        except Exception:
            logger.exception("Almacenamiento | error al revisar")
        await asyncio.sleep(600)
