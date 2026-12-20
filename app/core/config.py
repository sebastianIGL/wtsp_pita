"""Configuración de la aplicación (pydantic-settings).

Reglas:
  * Los nombres de variables de entorno son los que ya existen en producción; cada campo
    acepta además sus alias históricos (``SUPABASE_URL`` / ``SUPABASE_PROJECT_URL`` / …).
    El primer alias presente gana, igual que el antiguo ``_get_env``.
  * Un valor vacío cuenta como ausente (``env_ignore_empty``), igual que ``_get_env``.
  * Los nombres distinguen mayúsculas, como el entorno de Linux.
  * Solo es obligatorio lo imprescindible (Supabase). Todo lo demás es opcional: el módulo
    afectado se da por deshabilitado y se registra un aviso al arrancar.
  * Al arrancar se registran los NOMBRES de las variables cargadas y de las que faltan.
    Jamás se registran valores.

El entorno se vuelve a leer solo si cambió desde la última llamada (huella de los nombres
conocidos): en producción equivale a un singleton, y en pruebas respeta ``monkeypatch.setenv``.
"""
import os
import re
from typing import Dict, List, Optional, Tuple

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


MAX_BAJAS_PCT_DEFECTO = 25


def leer_max_bajas_pct(valor) -> Tuple[int, bool]:
    """``(porcentaje, válido)``: un entero de 1 a 100 («25» y «25.0» valen; «12.5», «0», «150», texto y vacío no). Si no es válido devuelve ``(25, False)``."""
    try:
        n = float(str(valor).strip().replace(",", "."))
    except (TypeError, ValueError):
        return MAX_BAJAS_PCT_DEFECTO, False
    if n != n or n != int(n) or not 1 <= n <= 100:
        return MAX_BAJAS_PCT_DEFECTO, False
    return int(n), True


_HORA_INVALIDA = -1
RECOVERY_MAX_ANTIGUEDAD_DEFECTO = 24


def _parse_hora(valor, minimo: int, maximo: int) -> Optional[int]:
    """Entero dentro de [minimo, maximo] o None."""
    try:
        n = int(str(valor).strip())
    except (TypeError, ValueError):
        return None
    return n if minimo <= n <= maximo else None


def _hora_o_marca(valor, minimo: int, maximo: int) -> int:
    n = _parse_hora(valor, minimo, maximo)
    return _HORA_INVALIDA if n is None else n


class ConfigError(RuntimeError):
    """Falta configuración imprescindible. El mensaje solo contiene nombres de variables."""


def _alias(*nombres: str):
    return AliasChoices(*nombres)


_VERDADERO = ("1", "true", "yes", "on")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_ignore_empty=True,
        extra="ignore",
        populate_by_name=False,
    )

    # ── Supabase (obligatorio) ──────────────────────────────────────────────
    supabase_url: Optional[str] = Field(None, validation_alias=_alias("SUPABASE_URL", "SUPABASE_PROJECT_URL", "SUPABASE_REST_URL"))
    supabase_service_role_key: Optional[str] = Field(None, validation_alias=_alias("SUPABASE_SERVICE_ROLE_KEY", "SUPABASE_SERVICE_KEY", "SUPABASE_SERVICE_ROLE"))
    supabase_anon_key: Optional[str] = Field(None, validation_alias=_alias("SUPABASE_ANON_KEY", "SUPABASE_KEY"))

    # ── WhatsApp (Meta) ─────────────────────────────────────────────────────
    wa_verify_token: Optional[str] = Field(None, validation_alias=_alias("WA_VERIFY_TOKEN", "WHATSAPP_VERIFY_TOKEN"))
    wa_access_token: Optional[str] = Field(None, validation_alias=_alias("WA_ACCESS_TOKEN", "WHATSAPP_ACCESS_TOKEN"))
    wa_phone_number_id: Optional[str] = Field(None, validation_alias=_alias("WA_PHONE_NUMBER_ID", "WHATSAPP_PHONE_NUMBER_ID"))
    wa_graph_version: str = Field("v22.0", validation_alias=_alias("WA_GRAPH_VERSION", "WHATSAPP_GRAPH_API_VERSION"))
    wa_waba_id: Optional[str] = Field(None, validation_alias=_alias("WA_WABA_ID", "WHATSAPP_WABA_ID"))
    # App Secret de la app de Meta (Configuración de la app → Básica): permite comprobar la firma del webhook.
    wa_app_secret: Optional[str] = Field(None, validation_alias=_alias("WA_APP_SECRET", "WHATSAPP_APP_SECRET"))
    # False (por defecto) = solo registrar el resultado de la firma. True = rechazar (403) lo que no tenga firma válida.
    wa_signature_enforce: bool = Field(False, validation_alias=_alias("WA_SIGNATURE_ENFORCE"))
    template_recordatorio_wa: str = Field("recordatorio_wtsp", validation_alias=_alias("TEMPLATE_RECORDATORIO_WA"))
    # Plantilla de Meta con un documento en el encabezado, para mandar la cotización en PDF por WhatsApp a quien no ha escrito en las últimas 24 h (vacía = no se usa).
    template_cotizacion_wa: str = Field("", validation_alias=_alias("TEMPLATE_COTIZACION_WA"))
    admin_notify_phone: Optional[str] = Field(None, validation_alias=_alias("ADMIN_NOTIFY_PHONE"))
    # Avisos a ejecutivos con cola en la base (tabla AvisoEjecutivo): sobreviven a un reinicio y no salen dos veces.
    # Apagado (por defecto) = el comportamiento de siempre: el aviso espera dormido en memoria hasta que abre el horario.
    # Requiere haber ejecutado antes la migración (tabla AvisoEjecutivo y función reclamar_avisos).
    avisos_persistentes: bool = Field(False, validation_alias=_alias("AVISOS_PERSISTENTES"))
    # Seguimiento automático (app/services/seguimiento_auto.py): APAGADO por defecto. Encendido, cada 10 minutos (de 9 a 19 h de Chile) avisa al ejecutivo y a administración de los clientes sin atender
    # por más de 24 h y, si hay plantillas configuradas, les escribe: una plantilla «por defecto» a quien sigue sin atender y una de «remarketing» a quien lleva más de 7 días sin responder.
    # Requiere haber ejecutado supabase/migraciones/2026-11-17_seguimiento_y_recotizacion.sql. Plantillas de Meta de solo texto; vacías = no se escribe a los clientes (solo se avisa al equipo).
    seguimiento_automatico: bool = Field(False, validation_alias=_alias("SEGUIMIENTO_AUTOMATICO"))
    # Chat (app/services/interesados_bot.py): avisos al equipo por interés del cliente y ficha para quien escribe por su cuenta. Encendidos por defecto; con "false" vuelve lo de antes.
    # CHAT_ASIGNAR_A: id del usuario que recibe esas fichas; vacío = el owner.
    avisos_interes: bool = Field(True, validation_alias=_alias("AVISOS_INTERES"))
    crear_ficha_chat: bool = Field(True, validation_alias=_alias("CREAR_FICHA_CHAT"))
    chat_asignar_a: str = Field("", validation_alias=_alias("CHAT_ASIGNAR_A"))
    # Aviso de almacenamiento (app/services/almacenamiento.py): el límite del plan en MB (1024 = plan gratuito de Supabase). 0 = sin aviso.
    almacenamiento_limite_mb: str = Field("1024", validation_alias=_alias("ALMACENAMIENTO_LIMITE_MB"))
    template_sin_atender_wa: str = Field("", validation_alias=_alias("TEMPLATE_SIN_ATENDER_WA"))
    template_remarketing_wa: str = Field("", validation_alias=_alias("TEMPLATE_REMARKETING_WA"))
    # Seminuevos de Buydepa (app/services/buydepa.py). Contrato público documentado: GET {BASE}/_web/apartments?page=N&pageSize=1000. La llave es OPCIONAL (cabecera X-Api-Key, solo se envía si tiene
    # valor: con una llave inválida Buydepa responde 401). Intervalo de la corrida automática en horas: 3 por defecto, 0 la apaga (la corrida manual del panel sigue funcionando).
    buydepa_api_base_url: str = Field("https://sales.core.buydepa.com/api", validation_alias=_alias("BUYDEPA_API_BASE_URL"))
    buydepa_api_key: Optional[str] = Field(None, validation_alias=_alias("BUYDEPA_API_KEY"))
    buydepa_sync_interval_hours: float = Field(3.0, validation_alias=_alias("BUYDEPA_SYNC_INTERVAL_HOURS"))
    # Mostrar en la ficha PÚBLICA de un seminuevo los números del pie de Buydepa. Apagado (por defecto) = la ficha no los muestra; la calculadora, la cotización y el bot sí los usan, con su nota.
    buydepa_mostrar_pie_publico: bool = Field(False, validation_alias=_alias("BUYDEPA_MOSTRAR_PIE_PUBLICO"))
    # Freno de la baja: si en una corrida dejarían de aparecer más de este porcentaje (entero de 1 a 100) de los departamentos activos, no se da de baja ninguno. Vacía o inválida = 25.
    buydepa_max_bajas_pct: int = Field(25, validation_alias=_alias("BUYDEPA_MAX_BAJAS_PCT"))
    # ID del contenedor de Google Tag Manager (GTM-XXXXXXX) para la medición del sitio PÚBLICO. Sin él (o con un valor que no tenga ese
    # formato) no se carga nada de Google ni se muestra el aviso de cookies. Con él, Tag Manager solo se carga si la persona lo acepta.
    gtm_id: Optional[str] = Field(None, validation_alias=_alias("GTM_ID"))
    # Píxel de Meta (publicidad): su ID es público (viaja en el código de la página). Sin la variable no cambia NADA en el sitio (ni aviso nuevo ni píxel): se enciende poniendo META_PIXEL_ID
    # en Railway (el de QueSubsidio es 1102415332870430), y solo se carga si la persona acepta «Publicidad» en el aviso de cookies.
    meta_pixel_id: Optional[str] = Field(None, validation_alias=_alias("META_PIXEL_ID"))
    google_maps_embed_key: str = Field("", validation_alias=_alias("GOOGLE_MAPS_EMBED_KEY"))      # opcional: con ella el mapa de las fichas es el de Google (Maps Embed API); sin ella, OpenStreetMap
    bot_reply_delay: int = Field(30, validation_alias=_alias("BOT_REPLY_DELAY"))
    # Horas (hora de Chile) entre las que el bot RESPONDE mensajes de texto. 0–24 = siempre (24/7).
    # No afecta a los avisos a ejecutivos, que tienen sus propios horarios fijos.
    horario_bot_inicio: int = Field(0, validation_alias=_alias("HORARIO_BOT_INICIO"))
    horario_bot_fin: int = Field(24, validation_alias=_alias("HORARIO_BOT_FIN"))
    # _recovery_loop ignora pendientes cuyo último mensaje entrante tenga más de estas horas (0 = sin tope).
    # 24 = ventana de WhatsApp para mensajes libres: pasado ese plazo Meta rechaza la respuesta.
    recovery_max_antiguedad_horas: int = Field(24, validation_alias=_alias("RECOVERY_MAX_ANTIGUEDAD_HORAS"))
    # Caché de usuario autenticado (app/core/user_cache.py). TTL 0 = desactivada.
    user_cache_ttl_segundos: int = Field(30, validation_alias=_alias("USER_CACHE_TTL_SEGUNDOS"))
    user_cache_max_entradas: int = Field(1000, validation_alias=_alias("USER_CACHE_MAX_ENTRADAS"))

    # ── Bot (Anthropic) ─────────────────────────────────────────────────────
    anthropic_api_key: Optional[str] = Field(None, validation_alias=_alias("ANTHROPIC_API_KEY"))

    # ── Correo (Gmail por cuenta de servicio) ───────────────────────────────
    google_service_account_json: Optional[str] = Field(None, validation_alias=_alias("GOOGLE_SERVICE_ACCOUNT_JSON"))
    email_admin: Optional[str] = Field(None, validation_alias=_alias("EMAIL_ADMIN"))

    # Quién puede usar «Cotizar» (enviar al cliente una cotización en PDF por correo o WhatsApp). Apagado (por defecto) = solo owner y administrador.
    # Encendido = también los ejecutivos (sobre los clientes que ya pueden ver).

    # ── Integraciones entrantes / salientes ─────────────────────────────────
    ingest_api_key: Optional[str] = Field(None, validation_alias=_alias("INGEST_API_KEY"))

    # ── Sitio y servidor ────────────────────────────────────────────────────
    site_url: Optional[str] = Field(None, validation_alias=_alias("SITE_URL"))
    enable_docs: bool = Field(False, validation_alias=_alias("ENABLE_DOCS"))
    # Solo desarrollo: las respuestas de error incluyen el detalle (por defecto el navegador solo ve un código).
    expose_error_detail: bool = Field(False, validation_alias=_alias("EXPOSE_ERROR_DETAIL"))
    log_level: str = Field("INFO", validation_alias=_alias("LOG_LEVEL"))
    host: str = Field("0.0.0.0", validation_alias=_alias("HOST"))
    port: int = Field(8000, validation_alias=_alias("PORT"))

    @field_validator("enable_docs", "expose_error_detail", "wa_signature_enforce", "avisos_persistentes", "seguimiento_automatico", "buydepa_mostrar_pie_publico", "avisos_interes", "crear_ficha_chat", mode="before")
    @classmethod
    def _enable_docs_laxo(cls, v):
        # Igual que antes: cualquier cosa distinta de 1/true/yes/on es False (nunca error)
        return str(v).strip().lower() in _VERDADERO

    @field_validator("buydepa_max_bajas_pct", mode="before")
    @classmethod
    def _tope_bajas_buydepa(cls, v):
        return leer_max_bajas_pct(v)[0]

    @field_validator("buydepa_sync_interval_hours", mode="before")
    @classmethod
    def _intervalo_buydepa(cls, v):
        # Un valor ilegible no debe impedir el arranque: vuelve a las 3 horas. Negativo = 0 (apagada).
        try:
            n = float(str(v).strip().replace(",", "."))
        except (TypeError, ValueError):
            return 3.0
        return n if n == n and n > 0 else 0.0

    @field_validator("gtm_id", mode="before")
    @classmethod
    def _gtm_id_valido(cls, v):
        # Solo se acepta un ID con el formato de Google; cualquier otra cosa se descarta (nunca error, y nunca llega a una página).
        texto = str(v or "").strip().upper()
        return texto if re.fullmatch(r"GTM-[A-Z0-9]{4,12}", texto) else None

    @field_validator("meta_pixel_id", mode="before")
    @classmethod
    def _meta_pixel_id_valido(cls, v):
        # Solo dígitos (los ID de píxel son numéricos); cualquier otra cosa se descarta: nunca error, y nunca llega a una página.
        texto = str(v or "").strip()
        return texto if re.fullmatch(r"[0-9]{8,20}", texto) else None

    @field_validator("horario_bot_inicio", mode="before")
    @classmethod
    def _inicio_valido(cls, v):
        return _hora_o_marca(v, 0, 23)

    @field_validator("horario_bot_fin", mode="before")
    @classmethod
    def _fin_valido(cls, v):
        return _hora_o_marca(v, 1, 24)

    @field_validator("user_cache_ttl_segundos", mode="before")
    @classmethod
    def _ttl_valido(cls, v):
        n = _parse_hora(v, 0, 600)
        return 30 if n is None else n

    @field_validator("user_cache_max_entradas", mode="before")
    @classmethod
    def _max_valido(cls, v):
        n = _parse_hora(v, 1, 100000)
        return 1000 if n is None else n

    @field_validator("recovery_max_antiguedad_horas", mode="before")
    @classmethod
    def _antiguedad_valida(cls, v):
        n = _parse_hora(v, 0, 8760)
        return RECOVERY_MAX_ANTIGUEDAD_DEFECTO if n is None else n

    @model_validator(mode="after")
    def _ventana_coherente(self):
        # Un horario no válido (valor ilegible, fuera de rango o inicio >= fin) no tumba el servicio ni
        # deja una ventana a medias: vuelve a 24/7 completo y el arranque avisa.
        if (_HORA_INVALIDA in (self.horario_bot_inicio, self.horario_bot_fin)
                or self.horario_bot_inicio >= self.horario_bot_fin):
            self.horario_bot_inicio, self.horario_bot_fin = 0, 24
        return self

    # Conveniencias que replican valores por defecto que antes vivían en cada sitio de uso
    @property
    def site_url_o_local(self) -> str:
        return self.site_url or "http://localhost:8000"


# ── Metadatos derivados de los campos ────────────────────────────────────────

def _aliases_de(campo: str) -> Tuple[str, ...]:
    va = Settings.model_fields[campo].validation_alias
    return tuple(va.choices) if isinstance(va, AliasChoices) else (str(va),)


NOMBRES_ENTORNO: Tuple[str, ...] = tuple(
    n for campo in Settings.model_fields for n in _aliases_de(campo)
)

OBLIGATORIAS: Tuple[str, ...] = ("supabase_url", "supabase_service_role_key")

# módulo → (campos necesarios, consecuencia de que falten)
MODULOS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "whatsapp_envio": (("wa_access_token", "wa_phone_number_id"),
                       "el bot no podrá enviar mensajes ni plantillas por WhatsApp"),
    "whatsapp_verificacion": (("wa_verify_token",),
                              "Meta no podrá verificar el webhook (GET /webhook responde 500)"),
    "webhook_firma": (("wa_app_secret",), "el webhook NO comprueba la firma de Meta: cualquiera que conozca la URL puede enviarle mensajes falsos al bot"),
    "whatsapp_plantillas": (("wa_waba_id",), "no se podrá listar las plantillas aprobadas de Meta"),
    "bot_ia": (("anthropic_api_key",), "el bot responde con eco en vez de usar el modelo"),
    "correo": (("google_service_account_json",), "no se podrán enviar correos (evaluaciones, contacto, avisos)"),
    "correo_admin": (("email_admin",), "no se enviarán avisos al correo del administrador"),
    "progreso_mi_camino": (("supabase_anon_key",), "/api/progreso responderá 401 a todos"),
    "ingesta": (("ingest_api_key",), "POST /prospectos/ingesta queda ABIERTO a cualquiera"),
    "sitio": (("site_url",), "CORS solo admite localhost y los enlaces de invitación apuntan a localhost"),
}


# ── Carga con huella del entorno ─────────────────────────────────────────────

_cache: Optional[Tuple[tuple, Settings]] = None


def _huella() -> tuple:
    return tuple(os.environ.get(n) for n in NOMBRES_ENTORNO)


def get_settings() -> Settings:
    global _cache
    h = _huella()
    if _cache is None or _cache[0] != h:
        _cache = (h, Settings())
    return _cache[1]


# ── Diagnóstico de arranque (solo nombres) ───────────────────────────────────

def _alias_presente(campo: str) -> Optional[str]:
    for n in _aliases_de(campo):
        if os.environ.get(n):
            return n
    return None


def diagnostico() -> Dict[str, List[str]]:
    """Nombres de variables cargadas y ausentes. Nunca incluye valores.

    ``usan_defecto``: ausentes pero con valor por defecto (no es un problema).
    ``faltan_opcionales``: ausentes y sin valor por defecto (el módulo afectado queda deshabilitado)."""
    cargadas: List[str] = []
    usan_defecto: List[str] = []
    faltan_obligatorias: List[str] = []
    faltan_opcionales: List[str] = []
    for campo, info in Settings.model_fields.items():
        usado = _alias_presente(campo)
        primario = _aliases_de(campo)[0]
        if usado:
            cargadas.append(usado)
        elif campo in OBLIGATORIAS:
            faltan_obligatorias.append(" | ".join(_aliases_de(campo)))
        elif info.default is not None:
            usan_defecto.append(primario)
        else:
            faltan_opcionales.append(primario)
    return {"cargadas": cargadas, "usan_defecto": usan_defecto,
            "faltan_obligatorias": faltan_obligatorias, "faltan_opcionales": faltan_opcionales}


def modulos_deshabilitados() -> List[Tuple[str, List[str], str]]:
    """(módulo, variables que faltan, consecuencia) de cada módulo opcional sin configurar."""
    salida = []
    for modulo, (campos, efecto) in MODULOS.items():
        faltan = [_aliases_de(c)[0] for c in campos if not _alias_presente(c)]
        if faltan:
            salida.append((modulo, faltan, efecto))
    return salida


def validar_obligatorias() -> None:
    """Lanza ConfigError (solo con nombres) si falta algo imprescindible."""
    faltan = diagnostico()["faltan_obligatorias"]
    if faltan:
        raise ConfigError(
            "Falta configuración obligatoria: " + "; ".join(faltan)
            + ". Defínela en las variables de entorno del servicio."
        )


def registrar_configuracion(logger) -> None:
    """Registra al arrancar qué variables hay (solo nombres) y qué módulos quedan deshabilitados.
    Lanza ConfigError si falta algo obligatorio (después de registrarlo)."""
    d = diagnostico()
    logger.info("Configuración: %d variables cargadas: %s", len(d["cargadas"]), ", ".join(d["cargadas"]) or "(ninguna)")
    if d["usan_defecto"]:
        logger.info("Configuración: ausentes, usan valor por defecto: %s", ", ".join(d["usan_defecto"]))
    if d["faltan_opcionales"]:
        logger.info("Configuración: opcionales ausentes (sin valor por defecto): %s", ", ".join(d["faltan_opcionales"]))
    for modulo, faltan, efecto in modulos_deshabilitados():
        logger.warning("Módulo deshabilitado o incompleto [%s]: falta %s → %s", modulo, ", ".join(faltan), efecto)
    for nombre in horario_bot_invalido():
        logger.warning("Configuración: %s tiene un valor no válido (debe ser un entero 0–23 para el inicio y 1–24 "
                       "para el fin, con inicio < fin): se usa el horario por defecto 24/7", nombre)
    if get_settings().expose_error_detail:
        logger.warning("EXPOSE_ERROR_DETAIL está activa: las respuestas de error incluyen el detalle interno. "
                       "Es solo para desarrollo; desactívala en producción")
    logger.info("Firma del webhook de WhatsApp: %s", describir_firma_webhook())
    if get_settings().wa_signature_enforce and not get_settings().wa_app_secret:
        logger.error("Configuración: WA_SIGNATURE_ENFORCE está activa pero falta WA_APP_SECRET: no se puede comprobar "
                     "la firma, así que NO se rechaza nada hasta que se defina WA_APP_SECRET")
    logger.info("Horario en que el bot responde mensajes de texto: %s", describir_horario_bot())
    logger.info("Avisos a ejecutivos: %s", describir_avisos())
    if os.environ.get("META_PIXEL_ID") and not get_settings().meta_pixel_id:
        logger.warning("Configuración: META_PIXEL_ID no es un número válido: se ignora (no se carga el píxel de Meta)")
    if os.environ.get("GTM_ID") and not get_settings().gtm_id:
        logger.warning("Configuración: GTM_ID no tiene el formato GTM-XXXXXXX: se ignora (no se carga Tag Manager ni se muestra el aviso de cookies)")
    logger.info("Medición del sitio público: %s", describir_medicion())
    if os.environ.get("RECOVERY_MAX_ANTIGUEDAD_HORAS") and _parse_hora(os.environ["RECOVERY_MAX_ANTIGUEDAD_HORAS"], 0, 8760) is None:
        logger.warning("Configuración: RECOVERY_MAX_ANTIGUEDAD_HORAS no es válida (entero 0–8760): se usa %d h",
                       RECOVERY_MAX_ANTIGUEDAD_DEFECTO)
    horas = get_settings().recovery_max_antiguedad_horas
    logger.info("Recovery: %s", f"ignora pendientes de más de {horas} h" if horas else "sin tope de antigüedad")
    for nombre, lo, hi in (("USER_CACHE_TTL_SEGUNDOS", 0, 600), ("USER_CACHE_MAX_ENTRADAS", 1, 100000)):
        if os.environ.get(nombre) and _parse_hora(os.environ[nombre], lo, hi) is None:
            logger.warning("Configuración: %s no es válida (entero %d–%d): se usa el valor por defecto", nombre, lo, hi)
    s_ = get_settings()
    logger.info("Caché de usuario: %s", f"TTL {s_.user_cache_ttl_segundos} s, máx. {s_.user_cache_max_entradas} entradas"
                if s_.user_cache_ttl_segundos else "desactivada")
    if d["faltan_obligatorias"]:
        logger.error("Configuración: faltan variables obligatorias: %s", "; ".join(d["faltan_obligatorias"]))
    validar_obligatorias()


def describir_horario_bot() -> str:
    s = get_settings()
    if (s.horario_bot_inicio, s.horario_bot_fin) == (0, 24):
        return "24/7 (sin restricción horaria)"
    return f"de {s.horario_bot_inicio}:00 a {s.horario_bot_fin}:00 hora de Chile"


def describir_avisos() -> str:
    if get_settings().avisos_persistentes:
        return "cola persistente en la base de datos (AVISOS_PERSISTENTES encendido; requiere la tabla AvisoEjecutivo)"
    return "espera en memoria hasta que abre el horario (AVISOS_PERSISTENTES apagado)"


def describir_medicion() -> str:
    partes = []
    partes.append("Google Tag Manager configurado (GTM_ID); solo se carga si la persona acepta «Medición»" if get_settings().gtm_id else "sin Tag Manager (GTM_ID no configurado): no se carga nada de Google")
    partes.append("píxel de Meta configurado (META_PIXEL_ID); solo se carga si la persona acepta «Publicidad»" if get_settings().meta_pixel_id else "sin píxel de Meta (META_PIXEL_ID vacío o inválido): no se carga nada de Meta")
    return "; ".join(partes) + ("" if (get_settings().gtm_id or get_settings().meta_pixel_id) else " (no se pide consentimiento)")


def describir_firma_webhook() -> str:
    s = get_settings()
    if not s.wa_app_secret:
        return "sin WA_APP_SECRET: no se comprueba la firma de Meta"
    if s.wa_signature_enforce:
        return "se RECHAZAN (403) los mensajes sin firma válida"
    return "modo vigilar: se registra si la firma es válida, pero no se rechaza nada"


def horario_bot_invalido() -> List[str]:
    """Nombres de las variables HORARIO_BOT_* definidas que provocan la vuelta a 24/7: valor no numérico
    o fuera de rango, o ventana con inicio >= fin. Solo nombres, nunca valores."""
    crudo_i, crudo_f = os.environ.get("HORARIO_BOT_INICIO"), os.environ.get("HORARIO_BOT_FIN")
    ini = _parse_hora(crudo_i, 0, 23) if crudo_i else None
    fin = _parse_hora(crudo_f, 1, 24) if crudo_f else None
    invalidas = [n for n, crudo, v in (("HORARIO_BOT_INICIO", crudo_i, ini), ("HORARIO_BOT_FIN", crudo_f, fin))
                 if crudo and v is None]
    if invalidas:
        return invalidas
    s = get_settings()
    if (s.horario_bot_inicio, s.horario_bot_fin) == (0, 24) and (crudo_i or crudo_f):
        # ambos legibles, pero la ventana no es coherente (p. ej. inicio 19 y fin 9): se descartó entera
        efectivo_i = ini if ini is not None else 0
        efectivo_f = fin if fin is not None else 24
        if efectivo_i >= efectivo_f:
            return [n for n, crudo in (("HORARIO_BOT_INICIO", crudo_i), ("HORARIO_BOT_FIN", crudo_f)) if crudo]
    return []
